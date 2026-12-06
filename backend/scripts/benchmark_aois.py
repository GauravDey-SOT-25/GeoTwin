"""
Multi-AOI end-to-end pipeline benchmark across 3 representative non-sensitive geographies:
  1. Dense Urban (Midtown Manhattan block, NY)
  2. Suburban / Institutional Campus (Mountain View, CA)
  3. Low-Density / Agricultural Edge (Davis, CA)

Measures per-stage timings, ONNX inference ms/chip, imagery coverage & GSD,
in-situ CV-vs-OSM metrics, 3D reconstruction volume/GLB size, and peak RSS memory.
"""
import asyncio
import json
from pathlib import Path
import resource
import sys
import time
from typing import Any

from shapely.geometry import shape

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings
from app.services.cv_pipeline import run_segmentation_and_vectorization
from app.services.geocoding import compute_polygon_metrics, make_coordinate_box_polygon
from app.services.imagery import fetch_and_tile_aoi_imagery
from app.services.osm_ingestor import fetch_dem_elevation, fetch_osm_context
from app.services.reconstruction import build_3d_digital_twin
from app.services.safety_analyzer import analyze_building_safety


BENCHMARK_AOIS = [
    {
        "slug": "dense_urban_nyc",
        "label": "Dense Urban Core (Midtown Manhattan, NY)",
        "lat": 40.7484,
        "lon": -73.9857,
        "half_size_m": 75.0,
        "zoom": 19,
    },
    {
        "slug": "suburban_campus_ca",
        "label": "Suburban / Institutional Campus (Mountain View, CA)",
        "lat": 37.4220,
        "lon": -122.0841,
        "half_size_m": 85.0,
        "zoom": 19,
    },
    {
        "slug": "low_density_rural_ca",
        "label": "Low-Density / Edge Parcel (Davis, CA)",
        "lat": 38.5449,
        "lon": -121.7405,
        "half_size_m": 85.0,
        "zoom": 19,
    },
]


async def benchmark_single_aoi(spec: dict[str, Any]) -> dict[str, Any]:
    t0 = time.perf_counter()
    poly = make_coordinate_box_polygon(spec["lat"], spec["lon"], half_size_m=spec["half_size_m"])
    metrics = compute_polygon_metrics(poly)
    coords = poly["coordinates"][0]
    bbox = {
        "west": min(c[0] for c in coords),
        "south": min(c[1] for c in coords),
        "east": max(c[0] for c in coords),
        "north": max(c[1] for c in coords),
    }

    t_img0 = time.perf_counter()
    img_meta = await fetch_and_tile_aoi_imagery(
        aoi_id=f"bench_{spec['slug']}",
        geojson_polygon=poly,
        bbox=bbox,
        area_sqm=metrics["area_sqm"],
        zoom=spec["zoom"],
    )
    t_img = time.perf_counter() - t_img0

    t_osm0 = time.perf_counter()
    osm_ctx = await fetch_osm_context(bbox, poly)
    t_osm = time.perf_counter() - t_osm0

    t_cv0 = time.perf_counter()
    cv_res = run_segmentation_and_vectorization(
        aoi_id=f"bench_{spec['slug']}",
        aoi_geojson=poly,
        imagery_meta=img_meta,
        osm_context=osm_ctx,
        probability_threshold=0.4371,
        model_variant="pretrained",
    )
    t_cv = time.perf_counter() - t_cv0

    t_dem0 = time.perf_counter()
    sample_pts = [(shape(b["geometry"]).centroid.x, shape(b["geometry"]).centroid.y) for b in cv_res["buildings"]]
    if not sample_pts:
        sample_pts = [(spec["lon"], spec["lat"])]
    dem_data = await fetch_dem_elevation(bbox, sample_pts)
    t_dem = time.perf_counter() - t_dem0

    t_saf0 = time.perf_counter()
    safety = analyze_building_safety(poly, cv_res["buildings"], osm_ctx)
    t_saf = time.perf_counter() - t_saf0

    t_3d0 = time.perf_counter()
    twin = build_3d_digital_twin(
        aoi_id=f"bench_{spec['slug']}",
        aoi_geojson=poly,
        buildings=cv_res["buildings"],
        dem_data=dem_data,
        osm_context=osm_ctx,
        safety_data=safety,
        reconstruction_mode="lod2_roof_terrain",
        mosaic_geotiff_path=img_meta["mosaic_geotiff_path"],
    )
    t_3d = time.perf_counter() - t_3d0

    total_s = time.perf_counter() - t0
    glb_path = Path(twin["mesh_glb_path"]) if twin.get("mesh_glb_path") else None
    glb_bytes = glb_path.stat().st_size if glb_path and glb_path.exists() else 0
    chips = max(1, int(cv_res.get("chips_processed", 1)))

    # macOS ru_maxrss is returned in bytes
    rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024), 2)

    return {
        "slug": spec["slug"],
        "label": spec["label"],
        "coordinates": {"lat": spec["lat"], "lon": spec["lon"]},
        "utm_epsg": metrics["utm_epsg"],
        "aoi_area_sqm": round(metrics["area_sqm"], 2),
        "timings_sec": {
            "imagery": round(t_img, 3),
            "overpass": round(t_osm, 3),
            "cv_dinov3s_onnx": round(t_cv, 3),
            "dem_elevation": round(t_dem, 3),
            "safety": round(t_saf, 3),
            "reconstruction_3d": round(t_3d, 3),
            "total": round(total_s, 3),
        },
        "imagery": {
            "provider": img_meta.get("provider"),
            "zoom_level": img_meta.get("zoom_level"),
            "resolution_m_per_px": img_meta.get("resolution_m_per_px"),
            "native_resolution_m": img_meta.get("native_resolution_m"),
            "acquisition_date": img_meta.get("acquisition_date"),
            "tile_count": img_meta.get("tile_count"),
            "tiles_requested": img_meta.get("tiles_requested"),
            "tile_coverage_pct": img_meta.get("tile_coverage_pct"),
            "corner_residual_m": img_meta.get("georeferencing_verification", {}).get("corner_residual_m"),
        },
        "cv_segmentation": {
            "execution_backend": cv_res.get("execution_backend"),
            "chips_processed": chips,
            "ms_per_chip": round((t_cv * 1000.0) / chips, 2),
            "cv_detected_count": cv_res.get("cv_detected_count"),
            "osm_documented_count": cv_res.get("osm_documented_count"),
            "fused_building_count": cv_res.get("fused_building_count"),
            "building_coverage_pct": cv_res.get("building_coverage_pct"),
            "mean_cv_confidence": cv_res.get("mean_cv_confidence"),
            "in_situ_osm_comparison": cv_res.get("in_situ_osm_comparison"),
        },
        "reconstruction_3d": {
            "mesh_glb_bytes": glb_bytes,
            "building_count": len(twin.get("buildings", [])),
            "reference_ground_elevation_m": twin.get("reference_ground_elevation_m"),
            "elevation_provenance": twin.get("elevation_provenance"),
        },
        "process_peak_rss_mb": rss_mb,
    }


async def main() -> None:
    settings = get_settings()
    settings.ensure_directories()
    results = []
    for spec in BENCHMARK_AOIS:
        print(f"Benchmarking {spec['label']} ({spec['lat']}, {spec['lon']})...", flush=True)
        res = await benchmark_single_aoi(spec)
        results.append(res)
        print(
            f"  -> total={res['timings_sec']['total']}s | buildings={res['cv_segmentation']['fused_building_count']} "
            f"| ONNX={res['cv_segmentation']['ms_per_chip']} ms/chip | RSS={res['process_peak_rss_mb']} MB",
            flush=True,
        )

    out_dir = BACKEND_DIR / "benchmarks"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "phase3_aoi_benchmarks.json"
    out_file.write_text(json.dumps({"benchmarks": results}, indent=2), encoding="utf-8")
    print(f"Saved benchmark results to {out_file}")


if __name__ == "__main__":
    asyncio.run(main())
