from typing import Any
from pyproj import Transformer
from shapely.geometry import LineString, mapping, shape
from shapely.ops import nearest_points, transform as shapely_transform

from app.services.geocoding import utm_crs_for_lon_lat


def analyze_building_safety(
    aoi_geojson: dict[str, Any],
    buildings: list[dict[str, Any]],
    osm_context: dict[str, Any],
) -> dict[str, Any]:
    """
    Evaluate emergency egress accessibility, evacuation connectivity, building separation,
    and aerial visible maintenance/deterioration indicators.

    POLICY GUARDRAIL: Never infers covert access routes, security blind spots, or security vulnerabilities.
    """
    aoi_geom = shape(aoi_geojson)
    utm_crs = utm_crs_for_lon_lat(aoi_geom.centroid.x, aoi_geom.centroid.y)
    to_utm = Transformer.from_crs("EPSG:4326", utm_crs, always_xy=True)
    to_wgs = Transformer.from_crs(utm_crs, "EPSG:4326", always_xy=True)

    roads = osm_context.get("roads", [])
    road_geoms_m = [shapely_transform(to_utm.transform, shape(r["geometry"])) for r in roads]

    entrances = osm_context.get("entrances_exits", [])
    entrance_pts_m = [shapely_transform(to_utm.transform, shape(e["geometry"])) for e in entrances]

    utilities = osm_context.get("utilities", [])
    hydrants_m = [
        shapely_transform(to_utm.transform, shape(u["geometry"]))
        for u in utilities
        if "hydrant" in str(u.get("label", "")).lower()
    ]

    veg_geoms_m = [
        shapely_transform(to_utm.transform, shape(v["geometry"]))
        for v in osm_context.get("vegetation", [])
    ]

    bldg_geoms_m = [shapely_transform(to_utm.transform, shape(b["geometry"])) for b in buildings]

    building_assessments: list[dict[str, Any]] = []
    evacuation_links: list[dict[str, Any]] = []
    maintenance_flags: list[str] = []
    egress_warnings: list[str] = []

    for i, b in enumerate(buildings):
        bg = bldg_geoms_m[i]
        label = b["label"]

        # 1. Nearest documented public road egress link
        nearest_road_dist_m = None
        nearest_road_name = None
        if road_geoms_m:
            best_d = float("inf")
            best_pts = None
            best_r = None
            for r_idx, rg in enumerate(road_geoms_m):
                d = bg.distance(rg)
                if d < best_d:
                    best_d = d
                    best_pts = nearest_points(bg.boundary, rg)
                    best_r = roads[r_idx]
            nearest_road_dist_m = round(float(best_d), 2)
            nearest_road_name = best_r.get("name") if best_r else "Road"
            if best_pts is not None:
                link_wgs = shapely_transform(to_wgs.transform, LineString([best_pts[0], best_pts[1]]))
                evacuation_links.append(
                    {
                        "building_label": label,
                        "target_road": nearest_road_name,
                        "distance_m": nearest_road_dist_m,
                        "geometry": mapping(link_wgs),
                        "provenance": "measured",
                    }
                )

        # 2. Inter-building setback / clearance
        min_neighbor_dist_m = None
        if len(bldg_geoms_m) > 1:
            dists = [bg.distance(other) for j, other in enumerate(bldg_geoms_m) if j != i]
            if dists:
                min_neighbor_dist_m = round(float(min(dists)), 2)

        # 3. Documented entrance/accessibility check within 15m of building
        nearby_entrances = [
            entrances[e_idx]
            for e_idx, ep in enumerate(entrance_pts_m)
            if bg.distance(ep) <= 15.0
        ]
        accessible_documented = any(
            (e.get("wheelchair") in ("yes", "designated")) for e in nearby_entrances
        ) or (b.get("wheelchair") in ("yes", "designated"))

        # 4. Nearest fire hydrant (if documented in OSM)
        hydrant_dist_m = None
        if hydrants_m:
            hydrant_dist_m = round(float(min(bg.distance(hp) for hp in hydrants_m)), 2)

        # 5. Vegetation encroachment check (< 2.5m)
        veg_encroachment = any(bg.distance(vg) < 2.5 for vg in veg_geoms_m)

        # 6. Aerial roof surface visual indicators
        rv = b.get("roof_visual_metrics", {})
        visual_indicators: list[str] = []
        if rv.get("provenance") == "measured":
            if rv.get("dark_patch_ratio", 0.0) > 0.28:
                visual_indicators.append(
                    f"Elevated dark roof pixel ratio ({rv['dark_patch_ratio']*100:.0f}%) — inspect for ponding, shading, or surface wear"
                )
            if rv.get("surface_heterogeneity_std", 0.0) > 0.16:
                visual_indicators.append(
                    f"High roof surface texture heterogeneity (std={rv['surface_heterogeneity_std']}) — verify roof condition on-site"
                )
            if rv.get("warm_discoloration_ratio", 0.0) > 0.25:
                visual_indicators.append(
                    "Warm/oxidized surface tone detected — check roofing material/corrosion status"
                )
        if veg_encroachment:
            visual_indicators.append("Documented vegetation within 2.5 m of footprint — check clearance & drainage")

        # Egress rating
        egress_status = "adequate"
        if nearest_road_dist_m is None:
            egress_status = "unverified_no_mapped_roads"
            egress_warnings.append(f"{label}: No mapped roads in AOI to verify public egress connectivity.")
        elif nearest_road_dist_m > 35.0:
            egress_status = "attention_long_egress_distance"
            egress_warnings.append(
                f"{label}: Nearest mapped public road ({nearest_road_name}) is {nearest_road_dist_m} m away (>35 m)."
            )
        if min_neighbor_dist_m is not None and min_neighbor_dist_m < 3.0:
            egress_warnings.append(
                f"{label}: Tight exterior separation ({min_neighbor_dist_m} m) to adjacent structure; verify fire lane clearance."
            )

        if visual_indicators:
            maintenance_flags.extend([f"{label}: {ind}" for ind in visual_indicators])

        building_assessments.append(
            {
                "building_label": label,
                "egress_status": egress_status,
                "nearest_road_name": nearest_road_name or "unavailable",
                "nearest_road_distance_m": nearest_road_dist_m,
                "road_connectivity_provenance": "measured" if nearest_road_dist_m is not None else "unavailable",
                "min_building_separation_m": min_neighbor_dist_m,
                "documented_entrances_count": len(nearby_entrances),
                "accessibility_status": (
                    "documented_accessible"
                    if accessible_documented
                    else ("documented_non_accessible" if b.get("wheelchair") == "no" else "unavailable")
                ),
                "nearest_fire_hydrant_m": hydrant_dist_m,
                "hydrant_provenance": "measured" if hydrant_dist_m is not None else "unavailable",
                "aerial_visual_maintenance_indicators": visual_indicators,
            }
        )

    return {
        "policy_compliance": "Public safety & emergency egress evaluation only (no security vulnerability or covert access inference).",
        "total_buildings_evaluated": len(buildings),
        "mapped_roads_count": len(roads),
        "documented_entrances_count": len(entrances),
        "documented_hydrants_count": len(hydrants_m),
        "evacuation_connectivity_summary": (
            f"{sum(1 for a in building_assessments if a['egress_status'] == 'adequate')}/{len(buildings)} "
            "structures have direct proximity (<35 m) to documented public road corridors."
            if buildings
            else "No buildings detected or documented in AOI."
        ),
        "egress_warnings": egress_warnings,
        "maintenance_indicators": maintenance_flags,
        "building_assessments": building_assessments,
        "evacuation_links": evacuation_links,
    }
