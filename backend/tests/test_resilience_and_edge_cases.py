import asyncio
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import AsyncMock, patch
import httpx
from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.main import app
from app.models.spatial import AsyncJob
from app.schemas.schemas import GeoJSONPolygon
from app.services.geocoding import compute_polygon_metrics, make_coordinate_box_polygon, parse_coordinate_string
from app.services.imagery import fetch_and_tile_aoi_imagery
from app.services.job_manager import AsyncJobManager, JobCancelledError
from app.services.osm_ingestor import fetch_dem_elevation, fetch_osm_context
from app.services.reconstruction import build_3d_digital_twin


def test_invalid_coordinates_and_self_intersecting_polygons():
    with pytest.raises(ValueError):
        parse_coordinate_string("not valid coordinates")
    with pytest.raises(ValueError):
        parse_coordinate_string("91.5, 0.0")

    # Bowtie self-intersecting polygon must fail validation
    with pytest.raises(ValidationError):
        GeoJSONPolygon(
            type="Polygon",
            coordinates=[
                [
                    [-122.085, 37.421],
                    [-122.083, 37.423],
                    [-122.085, 37.423],
                    [-122.083, 37.421],
                    [-122.085, 37.421],
                ]
            ],
        )

    settings = get_settings()
    with TestClient(app) as client:
        tok = client.post(
            "/api/auth/login",
            json={"email": "analyst@geotwin.local", "password": settings.DEV_DEMO_PASSWORD},
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {tok}"}

        bad_coord = client.post("/api/geo/validate-coords", headers=headers, json={"raw_input": "99.9, 10.0"})
        assert bad_coord.status_code == 422


def test_crs_utm_northern_and_southern_hemisphere():
    north_poly = make_coordinate_box_polygon(37.4220, -122.0841, half_size_m=50.0)
    north_m = compute_polygon_metrics(north_poly)
    assert north_m["utm_epsg"] == 32610
    assert 9800 <= north_m["area_sqm"] <= 10200

    # Sydney, Australia (Southern Hemisphere, UTM Zone 56S = 32756)
    south_poly = make_coordinate_box_polygon(-33.8688, 151.2093, half_size_m=50.0)
    south_m = compute_polygon_metrics(south_poly)
    assert south_m["utm_epsg"] == 32756
    assert 9800 <= south_m["area_sqm"] <= 10200


def test_graceful_recovery_on_failed_overpass_dem_and_imagery():
    poly = make_coordinate_box_polygon(37.4220, -122.0841, half_size_m=40.0)
    bbox = {"west": -122.0846, "south": 37.4216, "east": -122.0836, "north": 37.4224}

    # Overpass failure degrades gracefully without raising
    with patch("app.core.cache.DiskTTLCache.get_json", return_value=None):
        with patch("httpx.AsyncClient.post", new=AsyncMock(side_effect=httpx.ConnectError("Overpass unreachable"))):
            ctx = asyncio.run(fetch_osm_context(bbox, poly))
            assert isinstance(ctx, dict)
            assert ctx.get("status") == "unavailable"
            assert len(ctx.get("unavailable_fields", [])) >= 1

    # DEM failure degrades gracefully to empty/unavailable without blocking 3D reconstruction
    with patch("app.core.cache.DiskTTLCache.get_bytes", return_value=None):
        with patch("httpx.AsyncClient.get", new=AsyncMock(side_effect=httpx.ReadTimeout("DEM timeout"))):
            dem = asyncio.run(fetch_dem_elevation(bbox, [(-122.0841, 37.4220)]))
            assert dem.get("status") == "unavailable" or dem.get("mean_elevation_m") is None

        twin = build_3d_digital_twin(
            aoi_id="fallback_dem_test",
            aoi_geojson=poly,
            buildings=[],
            dem_data=dem,
            osm_context={"roads": [], "entrances_exits": [], "accessibility_stairs": [], "utilities": []},
            safety_data={"evacuation_links": [], "building_assessments": []},
        )
        assert twin["elevation_provenance"] == "unavailable"

        # Unavailable imagery tiles raises informative error (rather than silent corrupt raster)
        with patch(
            "app.services.imagery._fetch_single_tile",
            new=AsyncMock(side_effect=lambda client, cache, url, z, x, y, sem: (x, y, None, False)),
        ):
            with pytest.raises(RuntimeError):
                asyncio.run(fetch_and_tile_aoi_imagery("no_tiles_test", poly, bbox, area_sqm=6400.0, zoom=19))


def test_async_job_cancellation_and_startup_recovery():
    jm = AsyncJobManager()
    # Create an orphaned running job and ensure recover_interrupted_jobs marks it failed
    orphan_id = jm.create_job("aoi_analysis", "aoi-orphan", user_id="00000000-0000-0000-0000-000000000001")
    jm.update_job(orphan_id, status="running", stage="running", progress_pct=45, message="Mid-flight")

    recovered_count = jm.recover_interrupted_jobs()
    assert recovered_count >= 1
    orphan = jm.get_job(orphan_id)
    assert orphan is not None
    assert orphan["status"] == "failed"
    assert orphan["stage"] == "interrupted"

    # Cancellation flag check
    cancel_id = jm.create_job("aoi_analysis", "aoi-cancel", user_id="00000000-0000-0000-0000-000000000001")
    res = jm.request_cancel(cancel_id)
    assert res["cancel_requested"] is True
    assert jm.is_cancel_requested(cancel_id) is True

    # Clean up test job rows
    with SessionLocal() as db:
        for jid in (orphan_id, cancel_id):
            row = db.get(AsyncJob, jid)
            if row:
                db.delete(row)
        db.commit()


def test_concurrent_authenticated_requests():
    settings = get_settings()
    with TestClient(app) as client:
        tok = client.post(
            "/api/auth/login",
            json={"email": "analyst@geotwin.local", "password": settings.DEV_DEMO_PASSWORD},
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {tok}"}

        def _hit(i: int) -> int:
            if i % 2 == 0:
                return client.get("/api/health").status_code
            return client.get("/api/projects", headers=headers).status_code

        with ThreadPoolExecutor(max_workers=6) as pool:
            codes = list(pool.map(_hit, range(12)))
        assert all(c == 200 for c in codes)


def test_external_worker_atomic_job_claim():
    from worker import GracefulWorker

    jm = AsyncJobManager()
    jid = jm.create_job("aoi_analysis", "aoi-worker-claim", user_id="00000000-0000-0000-0000-000000000001")
    try:
        worker = GracefulWorker(once=True)
        claimed = worker.claim_next_job()
        assert claimed is not None
        assert claimed["status"] == "running"
        assert claimed["stage"] == "claimed"
    finally:
        with SessionLocal() as db:
            row = db.get(AsyncJob, jid)
            if row:
                db.delete(row)
            db.commit()
