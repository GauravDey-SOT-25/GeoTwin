from fastapi.testclient import TestClient
import pytest
from app.main import app


def test_health_and_project_aoi_crud_roundtrip():
    with TestClient(app) as client:
        r = client.get("/api/health")
        assert r.status_code == 200
        data = r.json()
        assert data["database"]["status"] == "connected"
        assert data["database"]["database"] == "geospatial_intelligence"

        # Validate coordinates endpoint
        vc = client.post("/api/geo/validate-coords?box_radius_m=90", json={"raw_input": "37.4220, -122.0841"})
        assert vc.status_code == 200
        vc_data = vc.json()
        assert vc_data["valid"] is True
        poly = vc_data["suggested_aoi_polygon"]

        # Create project
        p_res = client.post(
            "/api/projects",
            json={"name": "Integration Test Project", "center_lat": 37.422, "center_lon": -122.0841},
        )
        assert p_res.status_code == 200
        proj = p_res.json()

        # Create geographic area in MySQL InnoDB SRID 4326
        a_res = client.post(
            "/api/aois",
            json={
                "project_id": proj["id"],
                "name": "Test Boundary",
                "source": "coordinate_box",
                "geometry": poly,
            },
        )
        assert a_res.status_code == 200
        aoi = a_res.json()
        assert aoi["area_sqm"] > 10000

        # Update AOI name & geometry
        u_res = client.patch(f"/api/aois/{aoi['id']}", json={"name": "Updated Boundary"})
        assert u_res.status_code == 200
        assert u_res.json()["name"] == "Updated Boundary"

        # Test MySQL ST_Contains spatial query endpoint
        sp_res = client.get("/api/geo/spatial/nearby-buildings?lat=37.4220&lon=-122.0841&radius_m=500")
        assert sp_res.status_code == 200
        assert any(a["id"] == aoi["id"] for a in sp_res.json()["containing_areas"])

        # List AOIs
        list_res = client.get(f"/api/projects/{proj['id']}/aois")
        assert list_res.status_code == 200
        assert len(list_res.json()) == 1

        # Clean up
        del_res = client.delete(f"/api/projects/{proj['id']}")
        assert del_res.status_code == 200


def test_full_live_pipeline_overpass_dinov3s_3d_mysql_persistence():
    with TestClient(app) as client:
        vc = client.post("/api/geo/validate-coords?box_radius_m=80", json={"raw_input": "37.4220, -122.0841"})
        assert vc.status_code == 200
        poly = vc.json()["suggested_aoi_polygon"]

        proj = client.post(
            "/api/projects",
            json={"name": "Full Pipeline Test", "center_lat": 37.422, "center_lon": -122.0841},
        ).json()
        aoi = client.post(
            "/api/aois",
            json={
                "project_id": proj["id"],
                "name": "Mountain View Complex",
                "source": "coordinate_box",
                "geometry": poly,
            },
        ).json()

        run_res = client.post(
            f"/api/analysis/{aoi['id']}/run",
            json={
                "zoom_level": 19,
                "probability_threshold": 0.4371,
                "model_variant": "pretrained",
                "reconstruction_mode": "lod2_roof_terrain",
                "include_llm_report": True,
            },
        )
        assert run_res.status_code == 200, run_res.text
        run = run_res.json()
        assert run["status"] == "completed"
        assert run["summary_metrics"]["fused_building_count"] >= 1
        assert run["summary_metrics"]["dem_elevation"]["status"] == "ok"
        assert run["imagery"]["georeferencing_verification"]["corner_residual_m"] < 1.0
        assert run["mesh_download_url"] is not None

        # Test PATCH /api/buildings/{building_id} footprint & height edit
        first_bldg = run["reconstruction_3d"]["buildings"][0]
        b_patch = client.patch(
            f"/api/buildings/{first_bldg['id']}",
            json={"label": "Edited Building A", "height_m": 14.5, "roof_shape": "gabled"},
        )
        assert b_patch.status_code == 200
        assert b_patch.json()["label"] == "Edited Building A"
        assert b_patch.json()["height_provenance"] == "documented"

        # Verify MySQL ST_Distance_Sphere returns persisted buildings from this run
        sp_res = client.get("/api/geo/spatial/nearby-buildings?lat=37.4220&lon=-122.0841&radius_m=300")
        assert sp_res.status_code == 200
        assert len(sp_res.json()["buildings"]) >= 1

        # Verify downloadable GLB mesh & Markdown/HTML reports
        mesh_res = client.get(run["mesh_download_url"])
        assert mesh_res.status_code == 200
        assert len(mesh_res.content) > 100

        rep_md = client.get(f"/api/analysis/runs/{run['id']}/report?format=markdown")
        assert rep_md.status_code == 200
        assert "hotosm/dinov3s-buildings" in rep_md.text

        # Clean up test project (cascades to geographic_areas, imagery_assets, buildings, reconstruction_3d, analysis_results)
        del_res = client.delete(f"/api/projects/{proj['id']}")
        assert del_res.status_code == 200
