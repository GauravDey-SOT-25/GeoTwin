import math
from typing import Any, Literal
import uuid

import numpy as np
from PIL import Image
from pyproj import Transformer
import rasterio
from shapely.geometry import shape
from shapely.ops import transform as shapely_transform
import trimesh

from app.core.config import get_settings
from app.services.geocoding import utm_crs_for_lon_lat


def _sample_roof_color(
    mosaic_geotiff_path: str | None, poly_wgs: Any
) -> list[int] | None:
    """Sample median RGB roof pixel color from the georeferenced satellite GeoTIFF."""
    if not mosaic_geotiff_path:
        return None
    try:
        with rasterio.open(mosaic_geotiff_path) as src:
            to_src = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)
            cx, cy = to_src.transform(poly_wgs.centroid.x, poly_wgs.centroid.y)
            row, col = src.index(cx, cy)
            r0, r1 = max(0, row - 3), min(src.height, row + 4)
            c0, c1 = max(0, col - 3), min(src.width, col + 4)
            if r1 <= r0 or c1 <= c0:
                return None
            patch = src.read([1, 2, 3], window=rasterio.windows.Window(c0, r0, c1 - c0, r1 - r0))
            med = np.median(patch.reshape(3, -1), axis=1).astype(int)
            return [int(med[0]), int(med[1]), int(med[2]), 255]
    except Exception:
        return None


def _build_terrain_mesh(
    terrain_grid: list[dict[str, float]],
    to_utm: Transformer,
    cx: float,
    cy: float,
    base_dem_m: float,
) -> trimesh.Trimesh | None:
    """Construct a triangulated 3D ground surface mesh from measured Terrarium DEM grid points."""
    if len(terrain_grid) < 9:
        return None
    n = int(round(math.sqrt(len(terrain_grid))))
    if n * n != len(terrain_grid):
        return None
    verts = []
    for pt in terrain_grid:
        x_m, y_m = to_utm.transform(pt["lon"], pt["lat"])
        verts.append([x_m - cx, y_m - cy, float(pt["elevation_m"] - base_dem_m) - 0.15])
    faces = []
    for r in range(n - 1):
        for c in range(n - 1):
            i0 = r * n + c
            i1 = i0 + 1
            i2 = i0 + n
            i3 = i2 + 1
            faces.append([i0, i1, i3])
            faces.append([i0, i3, i2])
    mesh = trimesh.Trimesh(vertices=np.array(verts, dtype=np.float64), faces=np.array(faces, dtype=np.int64))
    mesh.visual.face_colors = [48, 62, 82, 210]
    return mesh


def _build_pitched_roof_cap(
    local_poly: Any,
    wall_top_z: float,
    roof_height_m: float,
    roof_shape: str,
    roof_color: list[int],
) -> trimesh.Trimesh | None:
    """Construct an approximate LOD2 gabled/hipped/pyramidal roof cap above the extruded walls."""
    try:
        minx, miny, maxx, maxy = local_poly.bounds
        rx, ry = (minx + maxx) / 2.0, (miny + maxy) / 2.0
        coords = list(local_poly.exterior.coords)[:-1]
        if len(coords) < 3:
            return None

        verts = [[x, y, wall_top_z] for x, y in coords]
        if roof_shape in ("gabled", "hipped"):
            dx = maxx - minx
            dy = maxy - miny
            if dx >= dy:
                inset = min(dx * 0.2, dy * 0.35) if roof_shape == "hipped" else 0.0
                r0 = [minx + inset, ry, wall_top_z + roof_height_m]
                r1 = [maxx - inset, ry, wall_top_z + roof_height_m]
            else:
                inset = min(dy * 0.2, dx * 0.35) if roof_shape == "hipped" else 0.0
                r0 = [rx, miny + inset, wall_top_z + roof_height_m]
                r1 = [rx, maxy - inset, wall_top_z + roof_height_m]
            idx_r0 = len(verts)
            verts.append(r0)
            idx_r1 = len(verts)
            verts.append(r1)
            faces = []
            m = len(coords)
            for i in range(m):
                j = (i + 1) % m
                d0 = math.hypot(coords[i][0] - r0[0], coords[i][1] - r0[1])
                d1 = math.hypot(coords[i][0] - r1[0], coords[i][1] - r1[1])
                apex = idx_r0 if d0 <= d1 else idx_r1
                faces.append([i, j, apex])
        else:
            # Pyramidal / pitched cap
            apex_idx = len(verts)
            verts.append([rx, ry, wall_top_z + roof_height_m])
            faces = [[i, (i + 1) % len(coords), apex_idx] for i in range(len(coords))]

        cap = trimesh.Trimesh(vertices=np.array(verts, dtype=np.float64), faces=np.array(faces, dtype=np.int64))
        cap.visual.face_colors = roof_color
        return cap
    except Exception:
        return None


def build_3d_digital_twin(
    aoi_id: str,
    aoi_geojson: dict[str, Any],
    buildings: list[dict[str, Any]],
    dem_data: dict[str, Any],
    osm_context: dict[str, Any],
    safety_data: dict[str, Any],
    reconstruction_mode: Literal["footprint_extrusion", "lod2_roof_terrain"] = "lod2_roof_terrain",
    mosaic_geotiff_path: str | None = None,
) -> dict[str, Any]:
    """
    Generate approximate exterior 3D building geometry separating:
      - `footprint_extrusion`: LOD1 vertical footprint extrusion
      - `lod2_roof_terrain`: Elevation-coupled LOD2 extrusion with DEM terrain mesh,
        documented roof geometry (gabled/hipped/pyramidal), and satellite roof color sampling.
    Explicitly tags every attribute as MEASURED, DOCUMENTED, INFERRED, or UNAVAILABLE.
    """
    settings = get_settings()
    aoi_geom = shape(aoi_geojson)
    c_lon, c_lat = aoi_geom.centroid.x, aoi_geom.centroid.y
    utm_crs = utm_crs_for_lon_lat(c_lon, c_lat)
    to_utm = Transformer.from_crs("EPSG:4326", utm_crs, always_xy=True)
    cx, cy = to_utm.transform(c_lon, c_lat)

    base_dem_m = dem_data.get("mean_elevation_m")
    if base_dem_m is None:
        base_dem_m = 0.0
        elev_provenance = "unavailable"
    else:
        elev_provenance = "measured"

    point_elevations = dem_data.get("point_elevations_m", [])
    scene_meshes: list[trimesh.Trimesh] = []

    if reconstruction_mode == "lod2_roof_terrain":
        terrain_mesh = _build_terrain_mesh(
            dem_data.get("terrain_grid", []), to_utm, cx, cy, float(base_dem_m)
        )
        if terrain_mesh is not None:
            scene_meshes.append(terrain_mesh)

    twin_buildings: list[dict[str, Any]] = []

    for idx, b in enumerate(buildings):
        poly_wgs = shape(b["geometry"])
        poly_utm = shapely_transform(to_utm.transform, poly_wgs)
        minx, miny, maxx, maxy = poly_utm.bounds
        width_m = round(float(maxx - minx), 2)
        depth_m = round(float(maxy - miny), 2)

        b_elev = (
            point_elevations[idx]
            if idx < len(point_elevations) and point_elevations[idx] is not None
            else base_dem_m
        )

        if b.get("height_m") is not None and b.get("height_provenance") in ("documented", "inferred"):
            height_m = float(b["height_m"])
            h_prov = b["height_provenance"]
            h_note = (
                "Documented OSM height tag"
                if h_prov == "documented"
                else f"Inferred from documented {b.get('levels')} levels × 3.2m"
            )
        else:
            area = max(14.0, float(b["area_sqm"]))
            height_m = round(max(4.0, min(22.0, 3.4 + math.sqrt(area) * 0.22)), 2)
            h_prov = "inferred"
            h_note = (
                "Approximate exterior visualization height inferred from footprint scale; "
                "no documented height or LiDAR DSM available"
            )

        roof_shape = b.get("roof_shape") or "flat"
        roof_prov = "documented" if b.get("roof_shape") else "inferred"
        sampled_roof_rgba = _sample_roof_color(mosaic_geotiff_path, poly_wgs)

        local_poly = shapely_transform(lambda x, y, z=None: (x - cx, y - cy), poly_utm)
        z_offset = float(b_elev - base_dem_m)
        try:
            wall_height = height_m
            roof_h = 0.0
            if reconstruction_mode == "lod2_roof_terrain" and roof_shape in ("gabled", "hipped", "pyramidal"):
                roof_h = round(min(3.5, max(1.2, height_m * 0.22)), 2)
                wall_height = max(2.5, height_m - roof_h)

            mesh = trimesh.creation.extrude_polygon(local_poly, height=wall_height)
            mesh.apply_translation([0.0, 0.0, z_offset])
            if b["source_type"] == "fused":
                wall_color = [56, 189, 248, 240]
            elif b["source_type"] == "osm_documented":
                wall_color = [52, 211, 153, 240]
            else:
                wall_color = [251, 191, 36, 230]

            if sampled_roof_rgba and reconstruction_mode == "lod2_roof_terrain":
                # Color top faces with measured satellite roof pixel color, walls with provenance color
                normals = mesh.face_normals
                face_cols = np.tile(np.array(wall_color, dtype=np.uint8), (len(normals), 1))
                top_mask = normals[:, 2] > 0.75
                face_cols[top_mask] = np.array(sampled_roof_rgba, dtype=np.uint8)
                mesh.visual.face_colors = face_cols
            else:
                mesh.visual.face_colors = wall_color

            scene_meshes.append(mesh)

            if roof_h > 0:
                cap = _build_pitched_roof_cap(
                    local_poly,
                    z_offset + wall_height,
                    roof_h,
                    roof_shape,
                    sampled_roof_rgba or wall_color,
                )
                if cap is not None:
                    scene_meshes.append(cap)
        except Exception:
            pass

        coords = list(poly_wgs.exterior.coords)
        twin_buildings.append(
            {
                "id": b.get("id") or b.get("osm_id") or f"bldg_{idx + 1}",
                "label": b["label"],
                "source_type": b["source_type"],
                "footprint_lonlat": [[round(pt[0], 7), round(pt[1], 7)] for pt in coords],
                "area_sqm": b["area_sqm"],
                "perimeter_m": b["perimeter_m"],
                "metric_bounds_m": {
                    "width_m": width_m,
                    "depth_m": depth_m,
                    "height_m": height_m,
                    "estimated_volume_m3": round(float(b["area_sqm"]) * height_m, 1),
                },
                "ground_elevation_m": round(float(b_elev), 2),
                "elevation_provenance": elev_provenance,
                "extruded_height_m": height_m,
                "height_provenance": h_prov,
                "height_methodology": h_note,
                "levels": b.get("levels"),
                "roof_shape": roof_shape,
                "roof_provenance": roof_prov,
                "roof_sampled_rgb": sampled_roof_rgba[:3] if sampled_roof_rgba else None,
                "confidence": b.get("confidence"),
                "documented_details": {
                    "wheelchair": b.get("wheelchair") or "unavailable",
                    "roof_material": b.get("roof_material") or "unavailable",
                    "building_use": (b.get("tags") or {}).get("building") or "unavailable",
                    "address": _format_osm_address(b.get("tags") or {}),
                },
                "roof_visual_metrics": b.get("roof_visual_metrics", {}),
            }
        )

    glb_path = settings.DATA_DIR / "meshes" / f"twin_{aoi_id}_{uuid.uuid4().hex[:8]}.glb"
    if scene_meshes:
        scene = trimesh.Scene(scene_meshes)
        glb_bytes = scene.export(file_type="glb")
        glb_path.write_bytes(glb_bytes)
        glb_exported = str(glb_path)
    else:
        glb_exported = None

    return {
        "reconstruction_mode": reconstruction_mode,
        "reconstruction_method": (
            "Footprint-based LOD1 vertical extrusion"
            if reconstruction_mode == "footprint_extrusion"
            else "LOD2 DEM terrain + documented roof geometry + satellite roof color projection"
        ),
        "external_3d_datasets": dem_data.get(
            "external_3d_datasets",
            {
                "lidar_point_cloud": "unavailable",
                "bim_cad": "unavailable",
                "multiview_photogrammetry": "unavailable",
            },
        ),
        "aoi_centroid": {"lat": round(c_lat, 7), "lon": round(c_lon, 7)},
        "utm_epsg": utm_crs.to_epsg(),
        "reference_ground_elevation_m": round(float(base_dem_m), 2),
        "elevation_provenance": elev_provenance,
        "terrain_relief_m": dem_data.get("relief_m"),
        "buildings": twin_buildings,
        "roads": osm_context.get("roads", []),
        "entrances_exits": osm_context.get("entrances_exits", []),
        "accessibility_stairs": osm_context.get("accessibility_stairs", []),
        "utilities": osm_context.get("utilities", []),
        "evacuation_links": safety_data.get("evacuation_links", []),
        "mesh_glb_path": glb_exported,
        "provenance_legend": {
            "measured": "Derived from georeferenced imagery pixels, UTM geometry, or Terrarium DEM elevation",
            "documented": "Verified OpenStreetMap / Esri / public dataset tags",
            "inferred": "CV model probability or geometric height heuristic (approximate)",
            "unavailable": "No reliable public, LiDAR, BIM/CAD, or multi-view sensor source available",
        },
    }


def _format_osm_address(tags: dict[str, Any]) -> str:
    parts = [
        tags.get("addr:housenumber"),
        tags.get("addr:street"),
        tags.get("addr:city"),
        tags.get("addr:postcode"),
    ]
    joined = " ".join(str(p) for p in parts if p)
    return joined if joined else "unavailable"
