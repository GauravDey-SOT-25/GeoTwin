import asyncio
import io
import math
from typing import Any
import httpx
import numpy as np
from PIL import Image
from pyproj import Transformer
from shapely.geometry import LineString, Point, Polygon, mapping, shape
from shapely.ops import transform as shapely_transform

from app.core.cache import DiskTTLCache
from app.core.config import get_settings
from app.services.geocoding import utm_crs_for_lon_lat
from app.services.imagery import deg2num, num2deg


OVERPASS_MIRRORS = [
    "https://overpass.openstreetmap.fr/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
]


def _extract_polygon_from_way(way_nodes: list[dict[str, float]]) -> Polygon | None:
    if len(way_nodes) < 4:
        return None
    coords = [(n["lon"], n["lat"]) for n in way_nodes]
    if coords[0] != coords[-1]:
        coords.append(coords[0])
    try:
        poly = Polygon(coords)
        if not poly.is_valid:
            poly = poly.buffer(0)
        if poly.is_valid and not poly.is_empty and poly.area > 0:
            return poly
    except Exception:
        return None
    return None


def _parse_float_tag(val: str | None) -> float | None:
    if not val:
        return None
    cleaned = str(val).strip().lower().replace("meters", "").replace("m", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None


def _parse_int_tag(val: str | None) -> int | None:
    if not val:
        return None
    try:
        return int(float(str(val).strip()))
    except ValueError:
        return None


async def fetch_osm_context(bbox: dict[str, float], aoi_geojson: dict[str, Any]) -> dict[str, Any]:
    """
    Query OpenStreetMap Overpass API for documented buildings, roads, vegetation,
    entrances/exits, accessibility features, stairs, and public utility markers.
    """
    settings = get_settings()
    cache = DiskTTLCache(settings.DATA_DIR / "cache", settings.TILE_CACHE_TTL_SECONDS)

    # Slightly pad bbox by ~35m (~0.00035 deg) so adjacent roads and access points are captured
    pad = 0.00045
    s, w, n, e = bbox["south"] - pad, bbox["west"] - pad, bbox["north"] + pad, bbox["east"] + pad
    cache_key = f"{s:.5f},{w:.5f},{n:.5f},{e:.5f}"
    cached = cache.get_json("overpass", cache_key, ttl=43200)

    raw_data: dict[str, Any] | None = cached
    if raw_data is None:
        query = f"""
[out:json][timeout:20];
(
  way["building"]({s},{w},{n},{e});
  relation["building"]({s},{w},{n},{e});
  way["highway"]({s},{w},{n},{e});
  way["landuse"~"forest|grass|meadow|park|recreation_ground|orchard"]({s},{w},{n},{e});
  way["leisure"~"park|garden"]({s},{w},{n},{e});
  way["natural"~"wood|scrub|grassland|tree_row"]({s},{w},{n},{e});
  node["natural"="tree"]({s},{w},{n},{e});
  node["entrance"]({s},{w},{n},{e});
  node["door"]({s},{w},{n},{e});
  node["emergency"]({s},{w},{n},{e});
  node["wheelchair"]({s},{w},{n},{e});
  node["highway"="elevator"]({s},{w},{n},{e});
  node["power"]({s},{w},{n},{e});
  way["power"~"substation|generator"]({s},{w},{n},{e});
  node["man_hole"]({s},{w},{n},{e});
);
out body geom;
"""
        urls = OVERPASS_MIRRORS if settings.OVERPASS_API_URL in OVERPASS_MIRRORS else [settings.OVERPASS_API_URL] + OVERPASS_MIRRORS
        headers = {"User-Agent": settings.GEOCODER_USER_AGENT, "Accept": "application/json"}
        last_err = None
        async with httpx.AsyncClient(timeout=18.0, headers=headers) as client:
            for url in urls:
                for attempt in range(2):
                    try:
                        resp = await client.post(url, data={"data": query})
                        resp.raise_for_status()
                        parsed = resp.json()
                        if not isinstance(parsed, dict) or "elements" not in parsed:
                            raise ValueError("Invalid Overpass JSON payload")
                        raw_data = parsed
                        cache.set_json("overpass", cache_key, raw_data)
                        break
                    except Exception as exc:
                        last_err = exc
                        if attempt == 0:
                            await asyncio.sleep(0.6)
                        continue
                if raw_data is not None:
                    break
        if raw_data is None:
            return {
                "status": "unavailable",
                "error": f"Overpass API unreachable: {last_err}",
                "buildings": [],
                "roads": [],
                "vegetation": [],
                "entrances_exits": [],
                "accessibility_stairs": [],
                "utilities": [],
                "unavailable_fields": [
                    "All OSM building attributes unavailable (Overpass API unreachable)"
                ],
                "attribution": "© OpenStreetMap contributors (ODbL)",
            }

    aoi_geom = shape(aoi_geojson)
    utm_crs = utm_crs_for_lon_lat(aoi_geom.centroid.x, aoi_geom.centroid.y)
    to_utm = Transformer.from_crs("EPSG:4326", utm_crs, always_xy=True)

    buildings: list[dict[str, Any]] = []
    roads: list[dict[str, Any]] = []
    vegetation: list[dict[str, Any]] = []
    entrances_exits: list[dict[str, Any]] = []
    accessibility_stairs: list[dict[str, Any]] = []
    utilities: list[dict[str, Any]] = []

    for el in raw_data.get("elements", []):
        tags = el.get("tags", {})
        el_type = el.get("type")
        el_id = f"{el_type}/{el.get('id')}"

        if el_type == "way" and "geometry" in el:
            geom_pts = el["geometry"]
            if "building" in tags:
                poly = _extract_polygon_from_way(geom_pts)
                if poly is None:
                    continue
                poly_m = shapely_transform(to_utm.transform, poly)
                height_val = _parse_float_tag(tags.get("height"))
                levels_val = _parse_int_tag(tags.get("building:levels"))
                if height_val is not None:
                    h_prov = "documented"
                elif levels_val is not None:
                    height_val = round(levels_val * 3.2, 2)
                    h_prov = "inferred"
                else:
                    h_prov = "unavailable"

                buildings.append(
                    {
                        "osm_id": el_id,
                        "name": tags.get("name") or tags.get("addr:housename") or f"OSM Building {el.get('id')}",
                        "building_type": tags.get("building"),
                        "geometry": mapping(poly),
                        "area_sqm": round(poly_m.area, 2),
                        "perimeter_m": round(poly_m.length, 2),
                        "height_m": height_val,
                        "height_provenance": h_prov,
                        "levels": levels_val,
                        "roof_shape": tags.get("roof:shape"),
                        "roof_material": tags.get("roof:material"),
                        "roof_levels": _parse_int_tag(tags.get("roof:levels")),
                        "wheelchair": tags.get("wheelchair"),
                        "tags": tags,
                        "in_aoi": poly.intersects(aoi_geom),
                        "provenance": "documented",
                    }
                )
            elif "highway" in tags:
                coords = [(n["lon"], n["lat"]) for n in geom_pts]
                if len(coords) < 2:
                    continue
                line = LineString(coords)
                hw = tags.get("highway", "")
                if hw in ("steps",) or tags.get("stairs") == "yes":
                    accessibility_stairs.append(
                        {
                            "osm_id": el_id,
                            "category": "stairs",
                            "label": tags.get("name") or "Documented Steps / Stairs",
                            "geometry": mapping(line),
                            "tags": tags,
                            "provenance": "documented",
                        }
                    )
                else:
                    line_m = shapely_transform(to_utm.transform, line)
                    roads.append(
                        {
                            "osm_id": el_id,
                            "name": tags.get("name") or hw.replace("_", " ").title(),
                            "highway": hw,
                            "surface": tags.get("surface"),
                            "width_m": _parse_float_tag(tags.get("width")),
                            "length_m": round(line_m.length, 2),
                            "geometry": mapping(line),
                            "tags": tags,
                            "provenance": "documented",
                        }
                    )
            elif any(k in tags for k in ("landuse", "leisure", "natural")):
                poly = _extract_polygon_from_way(geom_pts)
                if poly is not None:
                    poly_m = shapely_transform(to_utm.transform, poly)
                    vegetation.append(
                        {
                            "osm_id": el_id,
                            "label": tags.get("name") or tags.get("landuse") or tags.get("leisure") or tags.get("natural"),
                            "geometry": mapping(poly),
                            "area_sqm": round(poly_m.area, 2),
                            "tags": tags,
                            "provenance": "documented",
                        }
                    )
            elif "power" in tags:
                poly = _extract_polygon_from_way(geom_pts)
                if poly is not None:
                    utilities.append(
                        {
                            "osm_id": el_id,
                            "category": "power_infrastructure",
                            "label": tags.get("name") or f"Power {tags.get('power')}",
                            "geometry": mapping(poly),
                            "tags": tags,
                            "provenance": "documented",
                        }
                    )

        elif el_type == "node" and "lat" in el and "lon" in el:
            pt = Point(el["lon"], el["lat"])
            if "entrance" in tags or "door" in tags or tags.get("emergency") in ("exit", "emergency_ward_entrance"):
                entrances_exits.append(
                    {
                        "osm_id": el_id,
                        "category": "exit" if tags.get("entrance") == "exit" or tags.get("emergency") == "exit" else "entrance",
                        "label": tags.get("name") or f"Entrance ({tags.get('entrance', tags.get('door', 'documented'))})",
                        "geometry": mapping(pt),
                        "wheelchair": tags.get("wheelchair"),
                        "tags": tags,
                        "provenance": "documented",
                    }
                )
            if "wheelchair" in tags or tags.get("highway") == "elevator" or "ramp" in tags or "tactile_paving" in tags:
                accessibility_stairs.append(
                    {
                        "osm_id": el_id,
                        "category": "accessibility",
                        "label": tags.get("name") or tags.get("highway") or f"Accessibility ({tags.get('wheelchair', 'feature')})",
                        "geometry": mapping(pt),
                        "tags": tags,
                        "provenance": "documented",
                    }
                )
            if tags.get("emergency") == "fire_hydrant" or "power" in tags or "man_hole" in tags:
                utilities.append(
                    {
                        "osm_id": el_id,
                        "category": "utility",
                        "label": tags.get("emergency") or tags.get("power") or "Manhole",
                        "geometry": mapping(pt),
                        "tags": tags,
                        "provenance": "documented",
                    }
                )
            if tags.get("natural") == "tree":
                vegetation.append(
                    {
                        "osm_id": el_id,
                        "label": "Documented Tree",
                        "geometry": mapping(pt),
                        "area_sqm": 12.0,
                        "tags": tags,
                        "provenance": "documented",
                    }
                )

    # Track explicitly unavailable building details rather than inventing them
    unavailable_fields: list[str] = []
    if not entrances_exits:
        unavailable_fields.append("Documented entrances/exits/doors (none mapped in OSM for this AOI)")
    if not accessibility_stairs:
        unavailable_fields.append("Documented stairs/elevators/ramps/accessibility tags (none mapped in OSM)")
    if not utilities:
        unavailable_fields.append("Publicly documented utility infrastructure (none mapped in OSM)")
    if not any(b.get("roof_shape") for b in buildings):
        unavailable_fields.append("Documented roof shapes/materials (not mapped in OSM; 3D roof defaults to flat unless measured)")
    unavailable_fields.append("Interior floor plans, interior rooms, and window counts (not observable from nadir imagery or OSM)")

    return {
        "status": "ok",
        "buildings": buildings,
        "roads": roads,
        "vegetation": vegetation,
        "entrances_exits": entrances_exits,
        "accessibility_stairs": accessibility_stairs,
        "utilities": utilities,
        "unavailable_fields": unavailable_fields,
        "attribution": "© OpenStreetMap contributors (ODbL 1.0)",
    }


async def fetch_dem_elevation(bbox: dict[str, float], sample_points: list[tuple[float, float]]) -> dict[str, Any]:
    """
    Fetch AWS Terrarium elevation tiles (public DEM) to measure ground elevation in meters
    at AOI bounds and building centroids.
    """
    settings = get_settings()
    cache = DiskTTLCache(settings.DATA_DIR / "cache", settings.TILE_CACHE_TTL_SECONDS)
    z = 14
    x_min, y_min = deg2num(bbox["north"], bbox["west"], z)
    x_max, y_max = deg2num(bbox["south"], bbox["east"], z)

    # Limit DEM tiles to 4 max
    tiles: dict[tuple[int, int], np.ndarray] = {}
    headers = {"User-Agent": settings.GEOCODER_USER_AGENT}
    async with httpx.AsyncClient(timeout=12.0, headers=headers) as client:
        for y in range(y_min, min(y_max + 1, y_min + 2)):
            for x in range(x_min, min(x_max + 1, x_min + 2)):
                key = f"dem_{settings.TERRAIN_TILE_URL}|{z}/{x}/{y}"
                raw = cache.get_bytes("dem_tiles", key)
                if raw is None:
                    try:
                        resp = await client.get(settings.TERRAIN_TILE_URL.format(z=z, x=x, y=y))
                        resp.raise_for_status()
                        raw = resp.content
                        cache.set_bytes("dem_tiles", key, raw)
                    except Exception:
                        continue
                try:
                    arr = np.asarray(Image.open(io.BytesIO(raw)).convert("RGB"), dtype=np.float32)
                    elev = (arr[:, :, 0] * 256.0 + arr[:, :, 1] + arr[:, :, 2] / 256.0) - 32768.0
                    tiles[(x, y)] = elev
                except Exception:
                    continue

    if not tiles:
        return {
            "status": "unavailable",
            "provenance": "unavailable",
            "min_elevation_m": None,
            "max_elevation_m": None,
            "mean_elevation_m": None,
            "point_elevations_m": [None for _ in sample_points],
        }

    def sample_lon_lat(lon: float, lat: float) -> float | None:
        n = 2.0 ** z
        lat_rad = math.radians(max(min(lat, 85.0511), -85.0511))
        fx = (lon + 180.0) / 360.0 * n
        fy = (1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n
        tx, ty = int(fx), int(fy)
        arr = tiles.get((tx, ty))
        if arr is None:
            return None
        px = min(255, max(0, int((fx - tx) * 256)))
        py = min(255, max(0, int((fy - ty) * 256)))
        return round(float(arr[py, px]), 2)

    pts_elev = [sample_lon_lat(lon, lat) for lon, lat in sample_points]
    valid = [e for e in pts_elev if e is not None]

    # Sample a 5x5 terrain grid across the AOI bbox for 3D terrain mesh construction
    terrain_grid: list[dict[str, float]] = []
    for iy in range(5):
        frac_y = iy / 4.0
        lat_g = bbox["south"] + frac_y * (bbox["north"] - bbox["south"])
        for ix in range(5):
            frac_x = ix / 4.0
            lon_g = bbox["west"] + frac_x * (bbox["east"] - bbox["west"])
            eg = sample_lon_lat(lon_g, lat_g)
            if eg is not None:
                valid.append(eg)
                terrain_grid.append({"lon": round(lon_g, 7), "lat": round(lat_g, 7), "elevation_m": eg})

    relief_m = round(max(valid) - min(valid), 2) if valid else None

    return {
        "status": "ok" if valid else "unavailable",
        "provenance": "measured" if valid else "unavailable",
        "source": "Mapzen / AWS Open Data Terrarium DEM (SRTM/GMTED)",
        "min_elevation_m": round(min(valid), 2) if valid else None,
        "max_elevation_m": round(max(valid), 2) if valid else None,
        "mean_elevation_m": round(sum(valid) / len(valid), 2) if valid else None,
        "relief_m": relief_m,
        "point_elevations_m": pts_elev,
        "terrain_grid": terrain_grid,
        "external_3d_datasets": {
            "lidar_point_cloud": "unavailable — no public LAZ/COPC point-cloud dataset integrated for AOI",
            "bim_cad": "unavailable — no public IFC/CityGML/3DMR model linked in OpenStreetMap",
            "multiview_photogrammetry": "unavailable — single-epoch nadir satellite mosaic only (no oblique stereo pairs)",
        },
    }
