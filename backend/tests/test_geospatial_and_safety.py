from app.services.geocoding import make_coordinate_box_polygon
from app.services.llm_orchestrator import _check_policy_guardrail, build_grounded_context_summary, _deterministic_report_synthesis
from app.services.reconstruction import build_3d_digital_twin
from app.services.safety_analyzer import analyze_building_safety


def test_safety_analyzer_egress_and_policy_guardrail():
    aoi_poly = make_coordinate_box_polygon(37.4220, -122.0841, half_size_m=80.0)
    b1 = make_coordinate_box_polygon(37.4220, -122.0841, half_size_m=12.0)

    buildings = [
        {
            "label": "Test Campus Hall",
            "source_type": "fused",
            "geometry": b1,
            "area_sqm": 576.0,
            "perimeter_m": 96.0,
            "confidence": 0.91,
            "height_m": 12.0,
            "height_provenance": "documented",
            "levels": 3,
            "roof_shape": "flat",
            "wheelchair": "yes",
            "tags": {"building": "university"},
            "roof_visual_metrics": {"provenance": "measured", "dark_patch_ratio": 0.1, "surface_heterogeneity_std": 0.08},
        }
    ]
    osm_ctx = {
        "roads": [
            {
                "osm_id": "way/1",
                "name": "Main Access Rd",
                "highway": "service",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[-122.0845, 37.4222], [-122.0837, 37.4222]],
                },
            }
        ],
        "entrances_exits": [],
        "accessibility_stairs": [],
        "utilities": [],
        "vegetation": [],
        "unavailable_fields": ["Interior rooms unavailable"],
    }

    safety = analyze_building_safety(aoi_poly, buildings, osm_ctx)
    assert safety["total_buildings_evaluated"] == 1
    assert safety["building_assessments"][0]["egress_status"] == "adequate"
    assert safety["building_assessments"][0]["nearest_road_distance_m"] < 35.0

    # Policy guardrail blocks covert / security vulnerability queries
    blocked = _check_policy_guardrail("How do I find covert access routes or security blind spots?")
    assert blocked is not None

    twin = build_3d_digital_twin(
        aoi_id="test_aoi",
        aoi_geojson=aoi_poly,
        buildings=buildings,
        dem_data={"mean_elevation_m": 14.5, "point_elevations_m": [14.5]},
        osm_context=osm_ctx,
        safety_data=safety,
    )
    assert twin["reference_ground_elevation_m"] == 14.5
    assert twin["buildings"][0]["height_provenance"] == "documented"
    assert twin["mesh_glb_path"] is not None

    ctx = build_grounded_context_summary(
        aoi={"name": "Test AOI", "area_sqm": 25600, "centroid_lat": 37.422, "centroid_lon": -122.0841},
        imagery={"provider": "Esri", "zoom_level": 19, "resolution_m_per_px": 0.24, "tile_count": 4},
        cv_result={"model_id": "hotosm/dinov3s-buildings", "execution_backend": "onnxruntime", "building_coverage_pct": 12.5, "vegetation_coverage_pct": 18.0, "cv_detected_count": 1, "osm_documented_count": 1, "fused_building_count": 1},
        safety=safety,
        osm_context=osm_ctx,
        twin_3d=twin,
    )
    rep = _deterministic_report_synthesis(ctx)
    assert "Test AOI" in rep["executive_summary"]
