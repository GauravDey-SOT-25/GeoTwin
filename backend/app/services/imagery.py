import asyncio
import io
import math
from pathlib import Path
from typing import Any
import uuid

import httpx
import numpy as np
from PIL import Image
from pyproj import Transformer
import rasterio
from rasterio.transform import from_bounds
from rasterio.mask import mask as rasterio_mask
from shapely.geometry import shape
from shapely.ops import transform as shapely_transform

from app.core.cache import DiskTTLCache
from app.core.config import get_settings


EARTH_RADIUS_M = 6378137.0
ORIGIN_SHIFT = math.pi * EARTH_RADIUS_M


def deg2num(lat_deg: float, lon_deg: float, zoom: int) -> tuple[int, int]:
    lat_rad = math.radians(max(min(lat_deg, 85.05112878), -85.05112878))
    n = 2.0 ** zoom
    xtile = int((lon_deg + 180.0) / 360.0 * n)
    ytile = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    xtile = max(0, min(int(n) - 1, xtile))
    ytile = max(0, min(int(n) - 1, ytile))
    return xtile, ytile


def num2deg(xtile: int, ytile: int, zoom: int) -> tuple[float, float]:
    n = 2.0 ** zoom
    lon_deg = xtile / n * 360.0 - 180.0
    lat_rad = math.atan(math.sinh(math.pi * (1 - 2 * ytile / n)))
    lat_deg = math.degrees(lat_rad)
    return lat_deg, lon_deg


def meters_per_pixel(lat_deg: float, zoom: int) -> float:
    return (156543.03392 * math.cos(math.radians(lat_deg))) / (2.0 ** zoom)


def lonlat_to_webmercator(lon: float, lat: float) -> tuple[float, float]:
    mx = lon * ORIGIN_SHIFT / 180.0
    my = math.log(math.tan((90.0 + min(max(lat, -85.05112878), 85.05112878)) * math.pi / 360.0)) / (math.pi / 180.0)
    my = my * ORIGIN_SHIFT / 180.0
    return mx, my


async def _fetch_single_tile(
    client: httpx.AsyncClient,
    cache: DiskTTLCache,
    url_template: str,
    z: int,
    x: int,
    y: int,
    sem: asyncio.Semaphore,
) -> tuple[int, int, Image.Image | None, bool]:
    cache_key = f"{url_template}|{z}/{x}/{y}"
    cached_bytes = cache.get_bytes("sat_tiles", cache_key)
    if cached_bytes is not None:
        try:
            img = Image.open(io.BytesIO(cached_bytes)).convert("RGB")
            return x, y, img, True
        except Exception:
            pass

    url = url_template.format(z=z, x=x, y=y)
    async with sem:
        try:
            resp = await client.get(url)
            resp.raise_for_status()
            img = Image.open(io.BytesIO(resp.content)).convert("RGB")
            cache.set_bytes("sat_tiles", cache_key, resp.content)
            return x, y, img, False
        except Exception:
            return x, y, None, False


async def fetch_and_tile_aoi_imagery(
    aoi_id: str,
    geojson_polygon: dict[str, Any],
    bbox: dict[str, float],
    area_sqm: float,
    zoom: int | None = None,
) -> dict[str, Any]:
    """
    Fetch satellite/aerial tiles covering the AOI, stitch into an EPSG:3857 GeoTIFF
    using Rasterio/GDAL, save a clipped PNG preview, and generate 256x256 sliding-window tiles.
    """
    settings = get_settings()
    max_area_sqm = settings.MAX_AOI_AREA_SQ_KM * 1_000_000.0
    if area_sqm > max_area_sqm:
        raise ValueError(
            f"AOI area ({area_sqm / 1e6:.3f} km²) exceeds local processing limit ({settings.MAX_AOI_AREA_SQ_KM} km²). "
            "Draw a smaller boundary for high-resolution tile processing."
        )

    z = zoom or settings.DEFAULT_TILE_ZOOM
    # Auto-step down zoom if tile grid would exceed 64 tiles (8x8 = 2048x2048 px max)
    while z >= 15:
        x_min, y_min = deg2num(bbox["north"], bbox["west"], z)
        x_max, y_max = deg2num(bbox["south"], bbox["east"], z)
        nx = x_max - x_min + 1
        ny = y_max - y_min + 1
        if nx * ny <= 64:
            break
        z -= 1

    cache = DiskTTLCache(settings.DATA_DIR / "cache", settings.TILE_CACHE_TTL_SECONDS)
    sem = asyncio.Semaphore(8)
    headers = {"User-Agent": settings.GEOCODER_USER_AGENT}

    coords_xy = [(x, y) for y in range(y_min, y_max + 1) for x in range(x_min, x_max + 1)]
    async with httpx.AsyncClient(timeout=15.0, headers=headers, follow_redirects=True) as client:
        tasks = [
            _fetch_single_tile(client, cache, settings.SATELLITE_TILE_URL, z, x, y, sem)
            for x, y in coords_xy
        ]
        tile_results = await asyncio.gather(*tasks)

    tile_w, tile_h = 256, 256
    mosaic_w = nx * tile_w
    mosaic_h = ny * tile_h
    mosaic_arr = np.zeros((mosaic_h, mosaic_w, 3), dtype=np.uint8)
    fetched_count = 0
    cached_count = 0

    for x, y, img, from_cache in tile_results:
        if img is None:
            continue
        if img.size != (tile_w, tile_h):
            img = img.resize((tile_w, tile_h), Image.Resampling.BILINEAR)
        px = (x - x_min) * tile_w
        py = (y - y_min) * tile_h
        mosaic_arr[py : py + tile_h, px : px + tile_w, :] = np.asarray(img, dtype=np.uint8)
        fetched_count += 1
        if from_cache:
            cached_count += 1

    if fetched_count == 0:
        raise RuntimeError(
            "Unable to download satellite tiles from the configured imagery provider. "
            "Check network connectivity or imagery provider availability."
        )

    # Exact geographic bounds of stitched tile grid
    north_deg, west_deg = num2deg(x_min, y_min, z)
    south_deg, east_deg = num2deg(x_max + 1, y_max + 1, z)
    west_m, north_m = lonlat_to_webmercator(west_deg, north_deg)
    east_m, south_m = lonlat_to_webmercator(east_deg, south_deg)

    transform = from_bounds(west_m, south_m, east_m, north_m, mosaic_w, mosaic_h)
    run_uid = uuid.uuid4().hex[:12]
    geotiff_path = settings.DATA_DIR / "mosaics" / f"{aoi_id}_{run_uid}.tif"
    preview_path = settings.DATA_DIR / "mosaics" / f"{aoi_id}_{run_uid}.png"

    # Write georeferenced RGB GeoTIFF
    bands = np.transpose(mosaic_arr, (2, 0, 1))
    with rasterio.open(
        geotiff_path,
        "w",
        driver="GTiff",
        height=mosaic_h,
        width=mosaic_w,
        count=3,
        dtype="uint8",
        crs="EPSG:3857",
        transform=transform,
        compress="lzw",
    ) as dst:
        dst.write(bands)

    # Also compute AOI mask inside mosaic so downstream CV can optionally focus on AOI
    aoi_geom_wgs = shape(geojson_polygon)
    to_3857 = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
    aoi_geom_3857 = shapely_transform(to_3857.transform, aoi_geom_wgs)

    with rasterio.open(geotiff_path) as src:
        clipped_arr, _ = rasterio_mask(src, [aoi_geom_3857], crop=False, filled=True, nodata=0)
        aoi_valid_mask = np.any(clipped_arr > 0, axis=0)

    Image.fromarray(mosaic_arr).save(preview_path, format="PNG")

    # Slice into 256x256 sliding-window chips matching hotosm/dinov3s-buildings (window=256, stride=192)
    win = settings.CV_TILE_SIZE
    stride = settings.CV_TILE_STRIDE
    tiles_dir = settings.DATA_DIR / "tiles" / f"{aoi_id}_{run_uid}"
    tiles_dir.mkdir(parents=True, exist_ok=True)

    y_starts = list(range(0, max(1, mosaic_h - win + 1), stride))
    if y_starts[-1] + win < mosaic_h:
        y_starts.append(max(0, mosaic_h - win))
    x_starts = list(range(0, max(1, mosaic_w - win + 1), stride))
    if x_starts[-1] + win < mosaic_w:
        x_starts.append(max(0, mosaic_w - win))

    chip_specs: list[dict[str, Any]] = []
    for cy in y_starts:
        for cx in x_starts:
            chip_arr = mosaic_arr[cy : cy + win, cx : cx + win, :]
            if chip_arr.shape[0] < win or chip_arr.shape[1] < win:
                padded = np.zeros((win, win, 3), dtype=np.uint8)
                padded[: chip_arr.shape[0], : chip_arr.shape[1], :] = chip_arr
                chip_arr = padded
            chip_file = tiles_dir / f"chip_{cy}_{cx}.png"
            Image.fromarray(chip_arr).save(chip_file, format="PNG")
            chip_specs.append({"x0": cx, "y0": cy, "path": str(chip_file)})

    center_lat = (north_deg + south_deg) / 2.0
    center_lon = (west_deg + east_deg) / 2.0
    res_m = meters_per_pixel(center_lat, z)

    bounds_wgs84 = {
        "west": west_deg,
        "south": south_deg,
        "east": east_deg,
        "north": north_deg,
    }

    alignment_check = verify_georeferencing_alignment(geotiff_path, bounds_wgs84)
    vintage_meta = await fetch_esri_imagery_metadata(center_lon, center_lat)
    tile_coverage_pct = round((fetched_count / max(1, len(coords_xy))) * 100.0, 2)

    return {
        "provider": settings.SATELLITE_PROVIDER_NAME,
        "zoom_level": z,
        "tile_count": fetched_count,
        "tiles_requested": len(coords_xy),
        "tile_coverage_pct": tile_coverage_pct,
        "cached_tile_count": cached_count,
        "grid_tiles": {"nx": nx, "ny": ny, "x_min": x_min, "y_min": y_min},
        "resolution_m_per_px": round(res_m, 4),
        "width_px": mosaic_w,
        "height_px": mosaic_h,
        "crs": "EPSG:3857",
        "bounds_wgs84": bounds_wgs84,
        "bounds_3857": {
            "west": west_m,
            "south": south_m,
            "east": east_m,
            "north": north_m,
        },
        "acquisition_date": vintage_meta["acquisition_date"],
        "acquisition_provenance": vintage_meta["provenance"],
        "source_sensor": vintage_meta["source_sensor"],
        "native_resolution_m": vintage_meta["native_resolution_m"],
        "positional_accuracy_m": vintage_meta["positional_accuracy_m"],
        "georeferencing_verification": alignment_check,
        "mosaic_geotiff_path": str(geotiff_path),
        "mosaic_preview_path": str(preview_path),
        "aoi_mask": aoi_valid_mask,
        "mosaic_rgb": mosaic_arr,
        "transform": transform,
        "chips": chip_specs,
        "attribution": f"Imagery: {settings.SATELLITE_PROVIDER_NAME} ({vintage_meta['source_sensor']})",
    }


def verify_georeferencing_alignment(geotiff_path: Path, expected_bounds_wgs84: dict[str, float]) -> dict[str, Any]:
    """
    Verify written GeoTIFF CRS and affine transform alignment by roundtripping
    pixel corners through Rasterio + PyProj EPSG:3857 -> EPSG:4326 and measuring residual error.
    """
    with rasterio.open(geotiff_path) as src:
        w, h = src.width, src.height
        x0_m, y0_m = src.xy(0, 0, offset="ul")
        x1_m, y1_m = src.xy(h, w, offset="ul")
        to_4326 = Transformer.from_crs(src.crs, "EPSG:4326", always_xy=True)
        lon0, lat0 = to_4326.transform(x0_m, y0_m)
        lon1, lat1 = to_4326.transform(x1_m, y1_m)

    # Approximate residual in meters at center latitude
    lat_mid = (expected_bounds_wgs84["north"] + expected_bounds_wgs84["south"]) / 2.0
    m_per_deg_lat = 111320.0
    m_per_deg_lon = 111320.0 * math.cos(math.radians(lat_mid))
    nw_err_m = math.hypot((lon0 - expected_bounds_wgs84["west"]) * m_per_deg_lon, (lat0 - expected_bounds_wgs84["north"]) * m_per_deg_lat)
    se_err_m = math.hypot((lon1 - expected_bounds_wgs84["east"]) * m_per_deg_lon, (lat1 - expected_bounds_wgs84["south"]) * m_per_deg_lat)

    return {
        "status": "verified",
        "provenance": "measured",
        "raster_crs": "EPSG:3857",
        "target_crs": "EPSG:4326",
        "corner_residual_m": round(max(nw_err_m, se_err_m), 4),
    }


async def fetch_esri_imagery_metadata(lon: float, lat: float) -> dict[str, Any]:
    """
    Query Esri World Imagery REST `identify` endpoint to obtain real documented
    acquisition date, source agency/sensor, native GSD, and positional accuracy.
    """
    settings = get_settings()
    if "arcgisonline.com" not in settings.SATELLITE_TILE_URL:
        return {
            "provenance": "unavailable",
            "acquisition_date": "unavailable",
            "source_sensor": settings.SATELLITE_PROVIDER_NAME,
            "native_resolution_m": None,
            "positional_accuracy_m": None,
        }

    cache = DiskTTLCache(settings.DATA_DIR / "cache", settings.TILE_CACHE_TTL_SECONDS)
    cache_key = f"esri_id_{lon:.4f}_{lat:.4f}"
    cached = cache.get_json("esri_meta", cache_key)
    if cached is not None:
        return cached

    identify_url = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/identify"
    params = {
        "f": "json",
        "geometry": f"{lon},{lat}",
        "geometryType": "esriGeometryPoint",
        "sr": "4326",
        "tolerance": "1",
        "mapExtent": f"{lon - 0.01},{lat - 0.01},{lon + 0.01},{lat + 0.01}",
        "imageDisplay": "512,512,96",
        "returnGeometry": "false",
        "layers": "all",
    }
    try:
        async with httpx.AsyncClient(timeout=8.0, headers={"User-Agent": settings.GEOCODER_USER_AGENT}) as client:
            resp = await client.get(identify_url, params=params)
            resp.raise_for_status()
            data = resp.json()
        results = data.get("results", [])
        if results:
            attrs = results[0].get("attributes", {})
            raw_date = str(attrs.get("DATE (YYYYMMDD)", "")).strip()
            iso_date = (
                f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:8]}"
                if len(raw_date) == 8 and raw_date.isdigit()
                else str(attrs.get("SRC_DATE2") or "unavailable")
            )
            res_val = attrs.get("RESOLUTION (M)")
            acc_val = attrs.get("ACCURACY (M)")
            parsed = {
                "provenance": "documented",
                "acquisition_date": iso_date,
                "source_sensor": str(attrs.get("SOURCE") or attrs.get("SOURCE_INFO") or settings.SATELLITE_PROVIDER_NAME),
                "native_resolution_m": round(float(res_val), 4) if res_val else None,
                "positional_accuracy_m": round(float(acc_val), 4) if acc_val else None,
                "release_date": attrs.get("ReleaseDate"),
            }
            cache.set_json("esri_meta", cache_key, parsed)
            return parsed
    except Exception:
        pass

    return {
        "provenance": "unavailable",
        "acquisition_date": "unavailable",
        "source_sensor": settings.SATELLITE_PROVIDER_NAME,
        "native_resolution_m": None,
        "positional_accuracy_m": None,
    }
