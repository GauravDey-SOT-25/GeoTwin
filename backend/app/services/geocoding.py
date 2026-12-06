import math
import re
from typing import Any
import httpx
from pyproj import CRS, Transformer
from shapely.geometry import Polygon, shape
from shapely.ops import transform as shapely_transform

from app.core.cache import DiskTTLCache
from app.core.config import get_settings


DMS_RE = re.compile(
    r"""^\s*(\d{1,3})\s*[°d]\s*(\d{1,2})?\s*['′m]?\s*(\d{1,2}(?:\.\d+)?)?\s*["″s]?\s*([NSEW])\s*[,;\s]+\s*(\d{1,3})\s*[°d]\s*(\d{1,2})?\s*['′m]?\s*(\d{1,2}(?:\.\d+)?)?\s*["″s]?\s*([NSEW])\s*$""",
    re.IGNORECASE,
)


def parse_coordinate_string(raw: str) -> tuple[float, float]:
    """Parse decimal 'lat, lon' or DMS coordinate strings into validated (lat, lon)."""
    text = raw.strip()
    dms = DMS_RE.match(text)
    if dms:
        d1, m1, s1, h1, d2, m2, s2, h2 = dms.groups()
        v1 = float(d1) + float(m1 or 0) / 60.0 + float(s1 or 0) / 3600.0
        v2 = float(d2) + float(m2 or 0) / 60.0 + float(s2 or 0) / 3600.0
        if h1.upper() in ("S", "W"):
            v1 = -v1
        if h2.upper() in ("S", "W"):
            v2 = -v2
        if h1.upper() in ("E", "W") and h2.upper() in ("N", "S"):
            lat, lon = v2, v1
        else:
            lat, lon = v1, v2
    else:
        parts = [p for p in re.split(r"[\s,;]+", text) if p]
        if len(parts) != 2:
            raise ValueError("Enter coordinates as 'latitude, longitude' (e.g. 28.6139, 77.2090) or DMS.")
        lat = float(parts[0])
        lon = float(parts[1])

    if not (-90.0 <= lat <= 90.0) or not (-180.0 <= lon <= 180.0):
        raise ValueError(f"Coordinates ({lat}, {lon}) out of valid WGS84 bounds [-90..90, -180..180].")
    if math.isnan(lat) or math.isnan(lon) or math.isinf(lat) or math.isinf(lon):
        raise ValueError("Coordinates cannot be NaN or infinite.")
    return round(lat, 7), round(lon, 7)


def utm_crs_for_lon_lat(lon: float, lat: float) -> CRS:
    """Return the local WGS84 UTM CRS for accurate metric area/length calculations."""
    zone = int(math.floor((lon + 180.0) / 6.0) + 1)
    epsg = (32600 if lat >= 0 else 32700) + zone
    return CRS.from_epsg(epsg)


def compute_polygon_metrics(geojson_geom: dict[str, Any]) -> dict[str, Any]:
    """Compute metric area, perimeter, centroid, and WGS84 bbox using local UTM projection."""
    geom: Polygon = shape(geojson_geom)
    if not geom.is_valid:
        geom = geom.buffer(0)
    centroid = geom.centroid
    utm_crs = utm_crs_for_lon_lat(centroid.x, centroid.y)
    transformer = Transformer.from_crs("EPSG:4326", utm_crs, always_xy=True)
    geom_m = shapely_transform(transformer.transform, geom)

    minx, miny, maxx, maxy = geom.bounds
    return {
        "area_sqm": float(round(geom_m.area, 2)),
        "perimeter_m": float(round(geom_m.length, 2)),
        "centroid_lon": float(round(centroid.x, 7)),
        "centroid_lat": float(round(centroid.y, 7)),
        "utm_epsg": utm_crs.to_epsg(),
        "bbox": {
            "west": float(minx),
            "south": float(miny),
            "east": float(maxx),
            "north": float(maxy),
        },
    }


def make_coordinate_box_polygon(lat: float, lon: float, half_size_m: float = 120.0) -> dict[str, Any]:
    """Create a square WGS84 GeoJSON Polygon centered at (lat, lon) with half-width in meters."""
    utm_crs = utm_crs_for_lon_lat(lon, lat)
    to_utm = Transformer.from_crs("EPSG:4326", utm_crs, always_xy=True)
    to_wgs = Transformer.from_crs(utm_crs, "EPSG:4326", always_xy=True)
    cx, cy = to_utm.transform(lon, lat)
    corners_m = [
        (cx - half_size_m, cy - half_size_m),
        (cx + half_size_m, cy - half_size_m),
        (cx + half_size_m, cy + half_size_m),
        (cx - half_size_m, cy + half_size_m),
        (cx - half_size_m, cy - half_size_m),
    ]
    corners_wgs = [list(to_wgs.transform(x, y)) for x, y in corners_m]
    return {"type": "Polygon", "coordinates": [corners_wgs]}


async def search_places(query: str, limit: int = 6) -> list[dict[str, Any]]:
    """Search places worldwide via OpenStreetMap Nominatim with disk caching."""
    settings = get_settings()
    cache = DiskTTLCache(settings.DATA_DIR / "cache", settings.TILE_CACHE_TTL_SECONDS)
    norm_q = query.strip().lower()
    cached = cache.get_json("nominatim", f"{norm_q}:{limit}")
    if cached is not None:
        return cached

    params = {
        "q": query.strip(),
        "format": "jsonv2",
        "addressdetails": 1,
        "limit": min(max(limit, 1), 10),
    }
    headers = {"User-Agent": settings.GEOCODER_USER_AGENT}
    async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
        resp = await client.get(f"{settings.NOMINATIM_API_URL}/search", params=params, headers=headers)
        resp.raise_for_status()
        raw_results = resp.json()

    results = []
    for item in raw_results:
        bbox_raw = item.get("boundingbox")
        bbox = None
        if bbox_raw and len(bbox_raw) == 4:
            bbox = {
                "south": float(bbox_raw[0]),
                "north": float(bbox_raw[1]),
                "west": float(bbox_raw[2]),
                "east": float(bbox_raw[3]),
            }
        results.append(
            {
                "display_name": item.get("display_name", ""),
                "latitude": float(item["lat"]),
                "longitude": float(item["lon"]),
                "category": item.get("category", ""),
                "type": item.get("type", ""),
                "importance": item.get("importance"),
                "bbox": bbox,
                "attribution": "© OpenStreetMap contributors (Nominatim)",
            }
        )

    cache.set_json("nominatim", f"{norm_q}:{limit}", results)
    return results
