import logging
from typing import Any, Literal
import uuid

import cv2
import numpy as np
from PIL import Image
from pyproj import Transformer
import rasterio
from rasterio.features import rasterize, shapes as rasterio_shapes
from shapely.geometry import mapping, shape
from shapely.ops import transform as shapely_transform, unary_union

from app.core.config import get_settings
from app.services.geocoding import utm_crs_for_lon_lat
from ml.model_loader import get_model_manager

logger = logging.getLogger(__name__)


def _hann_2d_window(size: int = 256) -> np.ndarray:
    w1d = np.hanning(size).astype(np.float32)
    w1d = np.clip(w1d, 0.05, 1.0)
    return np.outer(w1d, w1d)


def run_segmentation_and_vectorization(
    aoi_id: str,
    aoi_geojson: dict[str, Any],
    imagery_meta: dict[str, Any],
    osm_context: dict[str, Any],
    probability_threshold: float | None = None,
    model_variant: Literal["pretrained", "finetuned"] = "pretrained",
) -> dict[str, Any]:
    """
    Execute modular CV pipeline:
    1. Run `hotosm/dinov3s-buildings` (pretrained or fine-tuned variant) across 256x256 sliding-window chips.
    2. Blend probability heatmap and threshold to binary building mask.
    3. Estimate vegetation & roof visual surface metrics from RGB pixels.
    4. Vectorize & georeference building polygons with Rasterio/Shapely/PyProj.
    5. Compute in-situ IoU/Dice/Precision/Recall against OSM footprints when available.
    6. Fuse with documented OSM footprints while preserving provenance.
    """
    settings = get_settings()
    thresh = probability_threshold or settings.CV_PROBABILITY_THRESHOLD
    mgr = get_model_manager()

    mosaic_rgb: np.ndarray = imagery_meta["mosaic_rgb"]
    aoi_mask: np.ndarray = imagery_meta["aoi_mask"]
    transform = imagery_meta["transform"]
    chips: list[dict[str, Any]] = imagery_meta["chips"]
    h, w, _ = mosaic_rgb.shape
    win_size = settings.CV_TILE_SIZE
    blend_win = _hann_2d_window(win_size)

    prob_accum = np.zeros((h, w), dtype=np.float32)
    weight_accum = np.zeros((h, w), dtype=np.float32)

    used_variant = model_variant
    for chip in chips:
        cx, cy = chip["x0"], chip["y0"]
        chip_img = np.asarray(Image.open(chip["path"]).convert("RGB"), dtype=np.uint8)
        try:
            prob_tile = mgr.predict_tile(chip_img, model_variant=used_variant)
        except FileNotFoundError:
            used_variant = "pretrained"
            prob_tile = mgr.predict_tile(chip_img, model_variant="pretrained")
        if prob_tile.shape != (win_size, win_size):
            prob_tile = cv2.resize(prob_tile, (win_size, win_size), interpolation=cv2.INTER_LINEAR)

        y_end = min(h, cy + win_size)
        x_end = min(w, cx + win_size)
        th = y_end - cy
        tw = x_end - cx
        prob_accum[cy:y_end, cx:x_end] += prob_tile[:th, :tw] * blend_win[:th, :tw]
        weight_accum[cy:y_end, cx:x_end] += blend_win[:th, :tw]

    cv_backend = f"onnxruntime ({mgr.execution_provider}) [{used_variant}]"
    prob_map = np.divide(prob_accum, np.maximum(weight_accum, 1e-6))
    prob_map = np.where(aoi_mask, prob_map, 0.0)

    # Binary mask + morphological cleanup
    binary_mask = (prob_map >= thresh).astype(np.uint8)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    binary_mask = cv2.morphologyEx(binary_mask, cv2.MORPH_OPEN, kernel)
    binary_mask = cv2.morphologyEx(binary_mask, cv2.MORPH_CLOSE, kernel)

    # Vegetation spectral proxy (Excess Green Index: ExG = 2G - R - B normalized)
    rgb_f = mosaic_rgb.astype(np.float32) / 255.0
    r, g, b = rgb_f[:, :, 0], rgb_f[:, :, 1], rgb_f[:, :, 2]
    exg = (2.0 * g - r - b)
    veg_mask = ((exg > 0.06) & (g > r) & (g > b) & aoi_mask & (binary_mask == 0)).astype(np.uint8)

    aoi_pixels = max(1, int(np.sum(aoi_mask)))
    res_m = float(imagery_meta["resolution_m_per_px"])
    px_area_sqm = res_m * res_m
    veg_area_sqm = round(float(np.sum(veg_mask)) * px_area_sqm, 2)
    veg_pct = round(float(np.sum(veg_mask)) / aoi_pixels * 100.0, 2)
    bldg_mask_pct = round(float(np.sum(binary_mask)) / aoi_pixels * 100.0, 2)

    # Save visual overlays (probability heatmap & RGB segmentation mask overlay)
    run_uid = uuid.uuid4().hex[:12]
    out_dir = settings.DATA_DIR / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    prob_preview_path = out_dir / f"prob_{aoi_id}_{run_uid}.png"
    mask_preview_path = out_dir / f"seg_{aoi_id}_{run_uid}.png"

    prob_u8 = np.clip(prob_map * 255.0, 0, 255).astype(np.uint8)
    prob_color = cv2.applyColorMap(prob_u8, cv2.COLORMAP_INFERNO)
    prob_color_rgb = cv2.cvtColor(prob_color, cv2.COLOR_BGR2RGB)
    blended_prob = cv2.addWeighted(mosaic_rgb, 0.45, prob_color_rgb, 0.55, 0)
    Image.fromarray(blended_prob).save(prob_preview_path, format="PNG")

    overlay = mosaic_rgb.copy()
    # Cyan/amber tint for detected buildings, green tint for vegetation
    overlay[binary_mask == 1] = (
        overlay[binary_mask == 1].astype(np.float32) * 0.45 + np.array([34, 211, 238]) * 0.55
    ).astype(np.uint8)
    overlay[veg_mask == 1] = (
        overlay[veg_mask == 1].astype(np.float32) * 0.55 + np.array([34, 197, 94]) * 0.45
    ).astype(np.uint8)
    Image.fromarray(overlay).save(mask_preview_path, format="PNG")

    # Vectorize building polygons from EPSG:3857 raster -> EPSG:4326 + local UTM metrics
    aoi_geom = shape(aoi_geojson)
    utm_crs = utm_crs_for_lon_lat(aoi_geom.centroid.x, aoi_geom.centroid.y)
    to_4326 = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)
    to_utm = Transformer.from_crs("EPSG:4326", utm_crs, always_xy=True)
    to_3857 = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)

    cv_buildings: list[dict[str, Any]] = []
    idx = 0
    for geom_dict, val in rasterio_shapes(binary_mask, mask=(binary_mask == 1), transform=transform):
        if val != 1:
            continue
        poly_3857 = shape(geom_dict)
        if not poly_3857.is_valid:
            poly_3857 = poly_3857.buffer(0)
        poly_wgs = shapely_transform(to_4326.transform, poly_3857)
        if not poly_wgs.is_valid:
            poly_wgs = poly_wgs.buffer(0)
        # Simplify slightly (~0.6m) for clean architectural polygons
        poly_utm = shapely_transform(to_utm.transform, poly_wgs)
        if poly_utm.area < 14.0:  # Ignore sub-14 m² noise artifacts
            continue
        poly_utm_simp = poly_utm.simplify(0.6, preserve_topology=True)
        to_wgs_from_utm = Transformer.from_crs(utm_crs, "EPSG:4326", always_xy=True)
        poly_wgs_simp = shapely_transform(to_wgs_from_utm.transform, poly_utm_simp)

        # Compute mean CV probability and aerial roof surface visual metrics inside footprint
        poly_px_mask = np.zeros((h, w), dtype=np.uint8)
        with rasterio.open(imagery_meta["mosaic_geotiff_path"]) as src:
            from rasterio.features import rasterize

            poly_3857_s = shapely_transform(to_3857.transform, poly_wgs_simp)
            poly_px_mask = rasterize(
                [(poly_3857_s, 1)], out_shape=(h, w), transform=src.transform, fill=0, dtype="uint8"
            )
        pix_sel = poly_px_mask == 1
        mean_conf = float(np.mean(prob_map[pix_sel])) if np.any(pix_sel) else float(thresh)
        roof_visual = _analyze_roof_visual_surface(rgb_f, pix_sel)

        idx += 1
        cv_buildings.append(
            {
                "temp_id": f"cv_{idx}",
                "label": f"Detected Structure {idx}",
                "source_type": "cv_detected",
                "geometry": mapping(poly_wgs_simp),
                "area_sqm": round(float(poly_utm.area), 2),
                "perimeter_m": round(float(poly_utm.length), 2),
                "confidence": round(mean_conf, 4),
                "roof_visual_metrics": roof_visual,
                "provenance": "inferred",
            }
        )

    # Fuse CV footprints with documented OSM footprints
    osm_buildings = [b for b in osm_context.get("buildings", []) if b.get("in_aoi", True)]
    in_situ_eval = _evaluate_in_situ_against_osm(cv_buildings, osm_buildings, aoi_geom, to_utm)
    fused_buildings = _fuse_cv_and_osm_buildings(cv_buildings, osm_buildings, to_utm, rgb_f, h, w, imagery_meta)

    confs = [b["confidence"] for b in cv_buildings if b.get("confidence") is not None]
    mean_cv_conf = round(float(np.mean(confs)), 4) if confs else None

    return {
        "model_id": settings.HF_BUILDING_MODEL_ID,
        "model_variant": used_variant,
        "execution_backend": cv_backend,
        "threshold": thresh,
        "chips_processed": len(chips),
        "building_coverage_pct": bldg_mask_pct,
        "vegetation_coverage_pct": veg_pct,
        "vegetation_area_sqm": veg_area_sqm,
        "cv_detected_count": len(cv_buildings),
        "osm_documented_count": len(osm_buildings),
        "fused_building_count": len(fused_buildings),
        "mean_cv_confidence": mean_cv_conf,
        "in_situ_evaluation": in_situ_eval,
        "buildings": fused_buildings,
        "mask_preview_path": str(mask_preview_path),
        "probability_preview_path": str(prob_preview_path),
        "attribution": (
            f"CV Model: {settings.HF_BUILDING_MODEL_ID} ({used_variant}, CC-BY-4.0); "
            f"OSM Context: © OpenStreetMap contributors (ODbL 1.0)"
        ),
    }


def _evaluate_in_situ_against_osm(
    cv_buildings: list[dict[str, Any]],
    osm_buildings: list[dict[str, Any]],
    aoi_geom_wgs: Any,
    to_utm: Transformer,
) -> dict[str, Any]:
    """
    Compute spatial polygon IoU, Dice, Precision, and Recall between CV predictions
    and documented OSM footprints clipped to the AOI. Never fabricated when OSM is empty.
    """
    if not osm_buildings:
        return {
            "status": "unavailable_no_osm_reference",
            "provenance": "unavailable",
            "iou": None,
            "dice": None,
            "precision": None,
            "recall": None,
        }

    aoi_utm = shapely_transform(to_utm.transform, aoi_geom_wgs)
    cv_geoms = [shapely_transform(to_utm.transform, shape(b["geometry"])).intersection(aoi_utm) for b in cv_buildings]
    osm_geoms = [shapely_transform(to_utm.transform, shape(b["geometry"])).intersection(aoi_utm) for b in osm_buildings]

    cv_union = unary_union([g for g in cv_geoms if not g.is_empty]) if cv_geoms else None
    osm_union = unary_union([g for g in osm_geoms if not g.is_empty]) if osm_geoms else None

    if osm_union is None or osm_union.area <= 0:
        return {
            "status": "unavailable_no_osm_reference",
            "provenance": "unavailable",
            "iou": None,
            "dice": None,
            "precision": None,
            "recall": None,
        }

    cv_area = cv_union.area if cv_union else 0.0
    osm_area = osm_union.area
    inter_area = cv_union.intersection(osm_union).area if (cv_union and not cv_union.is_empty) else 0.0
    union_area = cv_union.union(osm_union).area if (cv_union and not cv_union.is_empty) else osm_area

    return {
        "status": "measured_against_osm",
        "provenance": "measured",
        "reference_source": "OpenStreetMap Building Footprints (ODbL)",
        "iou": round(inter_area / max(union_area, 1e-6), 4),
        "dice": round((2.0 * inter_area) / max(cv_area + osm_area, 1e-6), 4),
        "precision": round(inter_area / max(cv_area, 1e-6), 4) if cv_area > 0 else 0.0,
        "recall": round(inter_area / max(osm_area, 1e-6), 4),
        "cv_area_sqm": round(cv_area, 2),
        "osm_area_sqm": round(osm_area, 2),
        "intersection_area_sqm": round(inter_area, 2),
    }


def _analyze_roof_visual_surface(rgb_f: np.ndarray, pix_sel: np.ndarray) -> dict[str, Any]:
    """
    Measure purely visual aerial roof pixel statistics (color variance, dark patch ratio)
    as surface heterogeneity indicators—never claiming structural engineering verdicts.
    """
    if not np.any(pix_sel):
        return {"provenance": "unavailable"}
    pixels = rgb_f[pix_sel]
    brightness = np.mean(pixels, axis=1)
    std_brightness = float(np.std(brightness))
    dark_ratio = float(np.mean(brightness < 0.22))
    rust_warm_ratio = float(np.mean((pixels[:, 0] - pixels[:, 2] > 0.12) & (pixels[:, 0] > 0.35)))
    return {
        "provenance": "measured",
        "mean_brightness": round(float(np.mean(brightness)), 3),
        "surface_heterogeneity_std": round(std_brightness, 3),
        "dark_patch_ratio": round(dark_ratio, 3),
        "warm_discoloration_ratio": round(rust_warm_ratio, 3),
    }


def _fuse_cv_and_osm_buildings(
    cv_buildings: list[dict[str, Any]],
    osm_buildings: list[dict[str, Any]],
    to_utm: Transformer,
    rgb_f: np.ndarray,
    h: int,
    w: int,
    imagery_meta: dict[str, Any],
) -> list[dict[str, Any]]:
    """
    Match CV-detected building polygons with documented OSM footprints by IoU/overlap.
    Preserves documented attributes while attaching CV confidence and visual roof measurements.
    """
    fused: list[dict[str, Any]] = []
    matched_osm: set[int] = set()
    to_3857 = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)

    cv_geoms = [shapely_transform(to_utm.transform, shape(b["geometry"])) for b in cv_buildings]
    osm_geoms = [shapely_transform(to_utm.transform, shape(b["geometry"])) for b in osm_buildings]

    for i, cv_b in enumerate(cv_buildings):
        cg = cv_geoms[i]
        best_j = None
        best_iou = 0.0
        for j, og in enumerate(osm_geoms):
            if not cg.intersects(og):
                continue
            inter = cg.intersection(og).area
            union = cg.union(og).area
            iou = inter / max(union, 1e-6)
            if iou > best_iou or (inter / max(min(cg.area, og.area), 1e-6) > 0.35 and best_j is None):
                best_iou = iou
                best_j = j

        if best_j is not None:
            matched_osm.add(best_j)
            ob = osm_buildings[best_j]
            # Prefer documented OSM geometry when matched with high overlap, else keep CV boundary
            use_osm_geom = best_iou >= 0.45
            fused.append(
                {
                    "label": ob["name"],
                    "source_type": "fused",
                    "geometry": ob["geometry"] if use_osm_geom else cv_b["geometry"],
                    "area_sqm": ob["area_sqm"] if use_osm_geom else cv_b["area_sqm"],
                    "perimeter_m": ob["perimeter_m"] if use_osm_geom else cv_b["perimeter_m"],
                    "confidence": cv_b["confidence"],
                    "iou_with_osm": round(best_iou, 3),
                    "osm_id": ob["osm_id"],
                    "height_m": ob["height_m"],
                    "height_provenance": ob["height_provenance"],
                    "levels": ob["levels"],
                    "roof_shape": ob["roof_shape"],
                    "roof_material": ob.get("roof_material"),
                    "wheelchair": ob.get("wheelchair"),
                    "tags": ob["tags"],
                    "roof_visual_metrics": cv_b["roof_visual_metrics"],
                }
            )
        else:
            fused.append(
                {
                    "label": cv_b["label"],
                    "source_type": "cv_detected",
                    "geometry": cv_b["geometry"],
                    "area_sqm": cv_b["area_sqm"],
                    "perimeter_m": cv_b["perimeter_m"],
                    "confidence": cv_b["confidence"],
                    "iou_with_osm": None,
                    "osm_id": None,
                    "height_m": None,
                    "height_provenance": "unavailable",
                    "levels": None,
                    "roof_shape": None,
                    "roof_material": None,
                    "wheelchair": None,
                    "tags": {},
                    "roof_visual_metrics": cv_b["roof_visual_metrics"],
                }
            )

    # Also include OSM buildings inside AOI that CV missed (e.g., heavily tree-canopy occluded)
    from rasterio.features import rasterize

    for j, ob in enumerate(osm_buildings):
        if j in matched_osm:
            continue
        poly_3857 = shapely_transform(to_3857.transform, shape(ob["geometry"]))
        px_mask = rasterize(
            [(poly_3857, 1)], out_shape=(h, w), transform=imagery_meta["transform"], fill=0, dtype="uint8"
        )
        roof_visual = _analyze_roof_visual_surface(rgb_f, px_mask == 1)
        fused.append(
            {
                "label": ob["name"],
                "source_type": "osm_documented",
                "geometry": ob["geometry"],
                "area_sqm": ob["area_sqm"],
                "perimeter_m": ob["perimeter_m"],
                "confidence": None,
                "iou_with_osm": None,
                "osm_id": ob["osm_id"],
                "height_m": ob["height_m"],
                "height_provenance": ob["height_provenance"],
                "levels": ob["levels"],
                "roof_shape": ob["roof_shape"],
                "roof_material": ob.get("roof_material"),
                "wheelchair": ob.get("wheelchair"),
                "tags": ob["tags"],
                "roof_visual_metrics": roof_visual,
            }
        )

    return fused
