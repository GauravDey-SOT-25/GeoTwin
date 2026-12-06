from pathlib import Path
from typing import Any, Callable
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel
from shapely import wkt as shapely_wkt
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box as shapely_box, mapping, shape
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal, get_db
from app.core.security import (
    bearer_scheme,
    ensure_project_access,
    get_current_user,
    require_roles,
    resolve_scoped_asset_user,
    sign_asset_url,
)
from app.models.spatial import (
    AnalysisResult,
    Building,
    GeographicArea,
    ImageryAsset,
    ModelRegistry,
    Reconstruction3D,
    User,
)
from app.schemas.schemas import AnalysisRequest, BuildingUpdate, LLMQueryRequest
from app.services.cv_pipeline import run_segmentation_and_vectorization
from app.services.geocoding import compute_polygon_metrics
from app.services.imagery import fetch_and_tile_aoi_imagery
from app.services.job_manager import get_job_manager
from app.services.llm_orchestrator import build_grounded_context_summary, generate_llm_reasoning
from app.services.osm_ingestor import fetch_dem_elevation, fetch_osm_context
from app.services.reconstruction import build_3d_digital_twin
from app.services.reports import render_html_report, render_markdown_report
from app.services.safety_analyzer import analyze_building_safety
from app.services.storage import AssetStorageService

router = APIRouter(prefix="/api", tags=["analysis"])


def _to_multipolygon_wkt(geom: Any) -> str:
    if isinstance(geom, Polygon):
        return MultiPolygon([geom]).wkt
    if isinstance(geom, MultiPolygon):
        return geom.wkt
    return MultiPolygon([Polygon(geom.exterior)]).wkt


def _serialize_run(
    run: AnalysisResult,
    area: GeographicArea | None = None,
    imagery: ImageryAsset | None = None,
    recon: Reconstruction3D | None = None,
    viewer_user_id: str | None = None,
) -> dict[str, Any]:
    img_meta = (imagery.metadata_json or {}) if imagery else {}

    def _artifact_url(uri: str | None) -> str | None:
        if not uri:
            return None
        if viewer_user_id:
            return sign_asset_url("/api/files/artifact", viewer_user_id, "artifact", uri, {"path": uri})
        return f"/api/files/artifact?path={uri}"

    mesh_url: str | None = None
    if recon and recon.mesh_storage_uri:
        base_mesh = f"/api/analysis/runs/{run.id}/mesh"
        mesh_url = sign_asset_url(base_mesh, viewer_user_id, "mesh", run.id) if viewer_user_id else base_mesh

    report_urls: dict[str, str] | None = None
    if viewer_user_id:
        base_rep = f"/api/analysis/runs/{run.id}/report"
        report_urls = {
            "markdown": sign_asset_url(base_rep, viewer_user_id, "report", run.id, {"format": "markdown"}),
            "html": sign_asset_url(base_rep, viewer_user_id, "report", run.id, {"format": "html"}),
            "json": sign_asset_url(base_rep, viewer_user_id, "report", run.id, {"format": "json"}),
        }

    return {
        "id": run.id,
        "aoi_id": run.area_id,
        "aoi": {
            "id": area.id,
            "name": area.name,
            "area_sqm": area.area_sqm,
            "centroid_lat": area.centroid_lat,
            "centroid_lon": area.centroid_lon,
            "bbox": area.bbox_json,
            "geometry": mapping(shapely_wkt.loads(area.boundary)),
        }
        if area
        else None,
        "imagery": {
            "id": imagery.id,
            "provider": imagery.provider,
            "zoom_level": imagery.zoom_level,
            "tile_count": imagery.tile_count,
            "tiles_requested": img_meta.get("tiles_requested", imagery.tile_count),
            "tile_coverage_pct": img_meta.get("tile_coverage_pct", 100.0),
            "resolution_m_per_px": imagery.resolution_m_per_px,
            "width_px": imagery.width_px,
            "height_px": imagery.height_px,
            "crs": imagery.crs,
            "bounds_wgs84": imagery.bounds_json,
            "acquisition_date": img_meta.get("acquisition_date", "unavailable"),
            "acquisition_provenance": img_meta.get("acquisition_provenance", "unavailable"),
            "source_sensor": img_meta.get("source_sensor", imagery.provider),
            "native_resolution_m": img_meta.get("native_resolution_m"),
            "positional_accuracy_m": img_meta.get("positional_accuracy_m"),
            "georeferencing_verification": img_meta.get("georeferencing_verification"),
            "mosaic_preview_url": _artifact_url(imagery.mosaic_preview_uri),
            "attribution": imagery.attribution,
        }
        if imagery
        else None,
        "status": run.status,
        "model_id": (run.summary_metrics_json or {}).get("model_id", "hotosm/dinov3s-buildings"),
        "model_variant": (run.summary_metrics_json or {}).get("model_variant", "pretrained"),
        "execution_backend": run.execution_backend,
        "summary_metrics": run.summary_metrics_json,
        "safety_assessment": run.safety_assessment_json,
        "reconstruction_3d": recon.scene_payload_json if recon else {},
        "llm_report": run.llm_report_json,
        "mask_preview_url": _artifact_url(run.mask_preview_uri),
        "probability_preview_url": _artifact_url(run.probability_preview_uri),
        "mesh_download_url": mesh_url,
        "report_urls": report_urls,
        "created_at": run.created_at.isoformat(),
    }


async def _execute_analysis_pipeline(
    aoi_id: str,
    payload: AnalysisRequest,
    db: Session,
    progress_cb: Callable[[int, str, str], None] | None = None,
    viewer_user_id: str | None = None,
) -> dict[str, Any]:
    area = db.get(GeographicArea, aoi_id)
    if not area:
        raise HTTPException(status_code=404, detail="Geographic area not found")

    aoi_geojson = mapping(shapely_wkt.loads(area.boundary))
    storage = AssetStorageService()

    if progress_cb:
        progress_cb(12, "imagery_fetch", "Fetching satellite tiles & verifying CRS alignment...")

    imagery_meta = await fetch_and_tile_aoi_imagery(
        aoi_id=area.id,
        geojson_polygon=aoi_geojson,
        bbox=area.bbox_json,
        area_sqm=area.area_sqm,
        zoom=payload.zoom_level,
    )

    tiff_info = storage.register_local_asset(imagery_meta["mosaic_geotiff_path"])
    preview_info = storage.register_local_asset(imagery_meta["mosaic_preview_path"])
    b_wgs = imagery_meta["bounds_wgs84"]
    footprint_poly = shapely_box(b_wgs["west"], b_wgs["south"], b_wgs["east"], b_wgs["north"])

    img_record = ImageryAsset(
        area_id=area.id,
        provider=imagery_meta["provider"],
        zoom_level=imagery_meta["zoom_level"],
        tile_count=imagery_meta["tile_count"],
        resolution_m_per_px=imagery_meta["resolution_m_per_px"],
        width_px=imagery_meta["width_px"],
        height_px=imagery_meta["height_px"],
        crs=imagery_meta["crs"],
        footprint=footprint_poly.wkt,
        bounds_json=b_wgs,
        storage_backend=tiff_info["storage_backend"],
        mosaic_geotiff_uri=tiff_info["uri"],
        mosaic_preview_uri=preview_info["uri"],
        tiles_dir_uri=str(Path(imagery_meta["chips"][0]["path"]).parent) if imagery_meta["chips"] else None,
        file_size_bytes=tiff_info["size_bytes"],
        checksum_sha256=tiff_info["sha256"],
        attribution=imagery_meta["attribution"],
        metadata_json={
            "cached_tile_count": imagery_meta["cached_tile_count"],
            "tiles_requested": imagery_meta["tiles_requested"],
            "tile_coverage_pct": imagery_meta["tile_coverage_pct"],
            "chips_count": len(imagery_meta["chips"]),
            "grid_tiles": imagery_meta["grid_tiles"],
            "acquisition_date": imagery_meta["acquisition_date"],
            "acquisition_provenance": imagery_meta["acquisition_provenance"],
            "source_sensor": imagery_meta["source_sensor"],
            "native_resolution_m": imagery_meta["native_resolution_m"],
            "positional_accuracy_m": imagery_meta["positional_accuracy_m"],
            "georeferencing_verification": imagery_meta["georeferencing_verification"],
        },
    )
    db.add(img_record)
    db.flush()

    if progress_cb:
        progress_cb(30, "osm_overpass", "Querying OpenStreetMap Overpass context...")
    osm_context = await fetch_osm_context(area.bbox_json, aoi_geojson)

    if progress_cb:
        progress_cb(48, "dinov3s_segmentation", f"Running hotosm/dinov3s-buildings ({payload.model_variant})...")
    cv_result = run_segmentation_and_vectorization(
        aoi_id=area.id,
        aoi_geojson=aoi_geojson,
        imagery_meta=imagery_meta,
        osm_context=osm_context,
        probability_threshold=payload.probability_threshold,
        model_variant=payload.model_variant,
    )
    buildings = cv_result["buildings"]
    for b in buildings:
        b["id"] = str(uuid.uuid4())

    if progress_cb:
        progress_cb(65, "dem_elevation", "Measuring ground elevation via Terrarium DEM...")
    sample_pts = [(shape(b["geometry"]).centroid.x, shape(b["geometry"]).centroid.y) for b in buildings]
    if not sample_pts:
        sample_pts = [(area.centroid_lon, area.centroid_lat)]
    dem_data = await fetch_dem_elevation(area.bbox_json, sample_pts)

    if progress_cb:
        progress_cb(76, "safety_analysis", "Evaluating emergency egress & maintenance indicators...")
    safety = analyze_building_safety(aoi_geojson, buildings, osm_context)

    if progress_cb:
        progress_cb(84, "3d_reconstruction", f"Reconstructing 3D digital twin ({payload.reconstruction_mode})...")
    twin_3d = build_3d_digital_twin(
        aoi_id=area.id,
        aoi_geojson=aoi_geojson,
        buildings=buildings,
        dem_data=dem_data,
        osm_context=osm_context,
        safety_data=safety,
        reconstruction_mode=payload.reconstruction_mode,
        mosaic_geotiff_path=imagery_meta["mosaic_geotiff_path"],
    )
    mesh_info = storage.register_local_asset(twin_3d["mesh_glb_path"]) if twin_3d.get("mesh_glb_path") else {}

    recon_record = Reconstruction3D(
        area_id=area.id,
        scene_bounds=footprint_poly.wkt,
        reference_elevation_m=twin_3d["reference_ground_elevation_m"],
        elevation_provenance=twin_3d["elevation_provenance"],
        building_count=len(twin_3d["buildings"]),
        mesh_format="glb",
        mesh_storage_uri=mesh_info.get("uri") or twin_3d.get("mesh_glb_path"),
        mesh_size_bytes=mesh_info.get("size_bytes"),
        mesh_checksum_sha256=mesh_info.get("sha256"),
        scene_payload_json=twin_3d,
    )
    db.add(recon_record)
    db.flush()

    if progress_cb:
        progress_cb(92, "llm_report", "Synthesizing grounded assessment report...")
    aoi_summary = {
        "id": area.id,
        "name": area.name,
        "area_sqm": area.area_sqm,
        "centroid_lat": area.centroid_lat,
        "centroid_lon": area.centroid_lon,
    }
    if payload.include_llm_report:
        grounded_ctx = build_grounded_context_summary(aoi_summary, imagery_meta, cv_result, safety, osm_context, twin_3d)
        llm_report = await generate_llm_reasoning(grounded_ctx, payload.user_query)
    else:
        llm_report = {"engine": "skipped", "executive_summary": "LLM report skipped by user request."}

    summary_metrics = {
        "model_id": cv_result["model_id"],
        "model_variant": cv_result["model_variant"],
        "building_coverage_pct": cv_result["building_coverage_pct"],
        "vegetation_coverage_pct": cv_result["vegetation_coverage_pct"],
        "vegetation_area_sqm": cv_result["vegetation_area_sqm"],
        "cv_detected_count": cv_result["cv_detected_count"],
        "osm_documented_count": cv_result["osm_documented_count"],
        "fused_building_count": cv_result["fused_building_count"],
        "mean_cv_confidence": cv_result["mean_cv_confidence"],
        "in_situ_evaluation": cv_result["in_situ_evaluation"],
        "chips_processed": cv_result["chips_processed"],
        "probability_threshold": cv_result["threshold"],
        "dem_elevation": dem_data,
        "unavailable_fields": osm_context.get("unavailable_fields", []),
        "attribution": cv_result["attribution"],
    }

    egress_links = safety.get("evacuation_links", [])
    if egress_links:
        egress_line = shape(egress_links[0]["geometry"])
        has_egress = True
    else:
        egress_line = LineString([(b_wgs["west"], b_wgs["south"]), (b_wgs["east"], b_wgs["north"])])
        has_egress = False

    active_model = db.execute(select(ModelRegistry).where(ModelRegistry.is_active == True)).scalars().first()  # noqa: E712

    mask_info = storage.register_local_asset(cv_result["mask_preview_path"]) if cv_result.get("mask_preview_path") else {}
    prob_info = storage.register_local_asset(cv_result["probability_preview_path"]) if cv_result.get("probability_preview_path") else {}

    run = AnalysisResult(
        area_id=area.id,
        imagery_asset_id=img_record.id,
        reconstruction_id=recon_record.id,
        model_registry_id=active_model.id if active_model else None,
        status="completed",
        execution_backend=cv_result["execution_backend"],
        primary_egress_line=egress_line.wkt,
        has_documented_egress=has_egress,
        summary_metrics_json=summary_metrics,
        safety_assessment_json=safety,
        llm_report_json=llm_report,
        mask_preview_uri=mask_info.get("uri") or cv_result["mask_preview_path"],
        probability_preview_uri=prob_info.get("uri") or cv_result["probability_preview_path"],
    )
    db.add(run)
    db.flush()
    recon_record.analysis_id = run.id

    if progress_cb:
        progress_cb(96, "persisting_mysql", "Persisting footprints and 3D twin to MySQL...")

    for idx, b in enumerate(buildings):
        poly = shape(b["geometry"])
        if not poly.is_valid:
            poly = poly.buffer(0)
        twin_b = twin_3d["buildings"][idx] if idx < len(twin_3d["buildings"]) else {}
        cent = poly.centroid
        db.add(
            Building(
                id=b["id"],
                area_id=area.id,
                analysis_id=run.id,
                label=b["label"],
                source_type=b["source_type"],
                footprint=_to_multipolygon_wkt(poly),
                centroid_point=Point(cent.x, cent.y).wkt,
                area_sqm=b["area_sqm"],
                perimeter_m=b["perimeter_m"],
                confidence=b.get("confidence"),
                height_m=twin_b.get("extruded_height_m"),
                height_provenance=twin_b.get("height_provenance", "unavailable"),
                levels=b.get("levels"),
                roof_shape=b.get("roof_shape"),
                ground_elevation_m=twin_b.get("ground_elevation_m"),
                osm_id=b.get("osm_id"),
                properties_json={
                    "tags": b.get("tags", {}),
                    "roof_visual_metrics": b.get("roof_visual_metrics", {}),
                },
            )
        )

    db.commit()
    db.refresh(run)
    return _serialize_run(run, area=area, imagery=img_record, recon=recon_record, viewer_user_id=viewer_user_id)


@router.post("/analysis/{aoi_id}/run")
async def run_full_aoi_analysis(
    aoi_id: str,
    payload: AnalysisRequest = AnalysisRequest(),
    user: User = Depends(require_roles("analyst", "admin")),
    db: Session = Depends(get_db),
):
    area = db.get(GeographicArea, aoi_id)
    if not area:
        raise HTTPException(status_code=404, detail="Geographic area not found")
    ensure_project_access(db, area.project_id, user, write=True)
    try:
        return await _execute_analysis_pipeline(aoi_id, payload, db, viewer_user_id=user.id)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Pipeline failed: {exc}") from exc


@router.post("/analysis/{aoi_id}/run-async")
async def run_aoi_analysis_async(
    aoi_id: str,
    payload: AnalysisRequest = AnalysisRequest(),
    user: User = Depends(require_roles("analyst", "admin")),
    db: Session = Depends(get_db),
):
    area = db.get(GeographicArea, aoi_id)
    if not area:
        raise HTTPException(status_code=404, detail="Geographic area not found")
    ensure_project_access(db, area.project_id, user, write=True)

    jm = get_job_manager()
    job_id = jm.create_job("aoi_analysis", aoi_id, user_id=user.id, payload_json=payload.model_dump())

    settings = get_settings()
    if settings.JOB_EXECUTION_MODE == "external_worker":
        return {"job_id": job_id, "status": "queued", "aoi_id": aoi_id, "execution_mode": "external_worker"}

    async def _coro(progress_cb: Callable[[int, str, str], None]) -> dict[str, Any]:
        session = SessionLocal()
        try:
            return await _execute_analysis_pipeline(
                aoi_id,
                payload,
                session,
                progress_cb=progress_cb,
                viewer_user_id=user.id,
            )
        finally:
            session.close()

    jm.launch_async_coro(job_id, _coro)
    return {"job_id": job_id, "status": "queued", "aoi_id": aoi_id, "execution_mode": "in_process"}


@router.get("/jobs")
def list_jobs(user: User = Depends(get_current_user)):
    uid = None if user.role == "admin" else user.id
    return get_job_manager().list_jobs(user_id=uid, limit=25)


@router.get("/jobs/{job_id}")
def get_job_status(job_id: str, user: User = Depends(get_current_user)):
    job = get_job_manager().get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if user.role != "admin" and job.get("user_id") and job["user_id"] != user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    return job


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str, user: User = Depends(get_current_user)):
    jm = get_job_manager()
    job = jm.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if user.role != "admin" and job.get("user_id") and job["user_id"] != user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    return jm.request_cancel(job_id)


@router.post("/jobs/{job_id}/retry")
async def retry_job(job_id: str, user: User = Depends(require_roles("analyst", "admin")), db: Session = Depends(get_db)):
    jm = get_job_manager()
    old = jm.get_job(job_id)
    if not old:
        raise HTTPException(status_code=404, detail="Job not found")
    if user.role != "admin" and old.get("user_id") and old["user_id"] != user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    if old["job_type"] != "aoi_analysis":
        raise HTTPException(status_code=400, detail="Only AOI analysis jobs can be retried via this endpoint")

    aoi_id = old["target_id"]
    area = db.get(GeographicArea, aoi_id)
    if not area:
        raise HTTPException(status_code=404, detail="Target AOI no longer exists")
    ensure_project_access(db, area.project_id, user, write=True)

    payload = AnalysisRequest(**(old.get("payload") or {}))
    new_job_id = jm.create_job(
        "aoi_analysis",
        aoi_id,
        user_id=user.id,
        payload_json=payload.model_dump(),
        retry_count=int(old.get("retry_count", 0)) + 1,
    )

    if get_settings().JOB_EXECUTION_MODE == "external_worker":
        return {"job_id": new_job_id, "status": "queued", "retry_of": job_id, "execution_mode": "external_worker"}

    async def _coro(progress_cb: Callable[[int, str, str], None]) -> dict[str, Any]:
        session = SessionLocal()
        try:
            return await _execute_analysis_pipeline(
                aoi_id,
                payload,
                session,
                progress_cb=progress_cb,
                viewer_user_id=user.id,
            )
        finally:
            session.close()

    jm.launch_async_coro(new_job_id, _coro)
    return {"job_id": new_job_id, "status": "queued", "retry_of": job_id, "execution_mode": "in_process"}


@router.get("/analysis/{aoi_id}/runs")
def list_aoi_runs(aoi_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    area = db.get(GeographicArea, aoi_id)
    if not area:
        raise HTTPException(status_code=404, detail="Geographic area not found")
    ensure_project_access(db, area.project_id, user, write=False)
    runs = db.execute(
        select(AnalysisResult).where(AnalysisResult.area_id == aoi_id).order_by(AnalysisResult.created_at.desc())
    ).scalars().all()
    out = []
    for r in runs:
        img = db.get(ImageryAsset, r.imagery_asset_id) if r.imagery_asset_id else None
        rec = db.get(Reconstruction3D, r.reconstruction_id) if r.reconstruction_id else None
        out.append(_serialize_run(r, area=area, imagery=img, recon=rec, viewer_user_id=user.id))
    return out


@router.get("/analysis/runs/{run_id}")
def get_analysis_run(run_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    run = db.get(AnalysisResult, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Analysis result not found")
    area = db.get(GeographicArea, run.area_id)
    if area:
        ensure_project_access(db, area.project_id, user, write=False)
    img = db.get(ImageryAsset, run.imagery_asset_id) if run.imagery_asset_id else None
    rec = db.get(Reconstruction3D, run.reconstruction_id) if run.reconstruction_id else None
    return _serialize_run(run, area=area, imagery=img, recon=rec, viewer_user_id=user.id)


@router.patch("/buildings/{building_id}")
def update_building_footprint(
    building_id: str,
    payload: BuildingUpdate,
    user: User = Depends(require_roles("analyst", "admin")),
    db: Session = Depends(get_db),
):
    """Edit a persisted building footprint polygon, height, roof shape, or label in MySQL."""
    bldg = db.get(Building, building_id)
    if not bldg:
        raise HTTPException(status_code=404, detail="Building not found")
    area = db.get(GeographicArea, bldg.area_id)
    if area:
        ensure_project_access(db, area.project_id, user, write=True)

    if payload.label is not None:
        bldg.label = payload.label.strip()
    if payload.height_m is not None:
        bldg.height_m = payload.height_m
        bldg.height_provenance = "documented"
    if payload.roof_shape is not None:
        bldg.roof_shape = payload.roof_shape.strip()

    new_coords = None
    if payload.geometry is not None:
        geom_dict = payload.geometry.model_dump()
        metrics = compute_polygon_metrics(geom_dict)
        poly = shape(geom_dict)
        if not poly.is_valid:
            poly = poly.buffer(0)
        bldg.footprint = _to_multipolygon_wkt(poly)
        bldg.centroid_point = Point(metrics["centroid_lon"], metrics["centroid_lat"]).wkt
        bldg.area_sqm = metrics["area_sqm"]
        bldg.perimeter_m = metrics["perimeter_m"]
        new_coords = [[round(pt[0], 7), round(pt[1], 7)] for pt in list(poly.exterior.coords)]

    # Sync updated footprint/height into associated Reconstruction3D scene payload
    if bldg.analysis_id:
        run = db.get(AnalysisResult, bldg.analysis_id)
        if run and run.reconstruction_id:
            recon = db.get(Reconstruction3D, run.reconstruction_id)
            if recon and recon.scene_payload_json:
                scene = dict(recon.scene_payload_json)
                updated_bldgs = []
                for item in scene.get("buildings", []):
                    if item.get("id") == bldg.id:
                        item = dict(item)
                        item["label"] = bldg.label
                        item["area_sqm"] = bldg.area_sqm
                        item["perimeter_m"] = bldg.perimeter_m
                        if bldg.height_m is not None:
                            item["extruded_height_m"] = bldg.height_m
                            item["height_provenance"] = bldg.height_provenance
                        if bldg.roof_shape:
                            item["roof_shape"] = bldg.roof_shape
                            item["roof_provenance"] = "documented"
                        if new_coords:
                            item["footprint_lonlat"] = new_coords
                    updated_bldgs.append(item)
                scene["buildings"] = updated_bldgs
                recon.scene_payload_json = scene

    db.commit()
    db.refresh(bldg)
    return {
        "id": bldg.id,
        "label": bldg.label,
        "area_sqm": bldg.area_sqm,
        "perimeter_m": bldg.perimeter_m,
        "height_m": bldg.height_m,
        "height_provenance": bldg.height_provenance,
        "roof_shape": bldg.roof_shape,
        "geometry": mapping(shapely_wkt.loads(bldg.footprint)),
    }


@router.post("/analysis/llm-query")
async def query_llm_orchestrator(
    payload: LLMQueryRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    area = db.get(GeographicArea, payload.aoi_id)
    if not area:
        raise HTTPException(status_code=404, detail="Geographic area not found")
    ensure_project_access(db, area.project_id, user, write=False)

    if payload.analysis_run_id:
        run = db.get(AnalysisResult, payload.analysis_run_id)
    else:
        run = db.execute(
            select(AnalysisResult).where(AnalysisResult.area_id == area.id).order_by(AnalysisResult.created_at.desc())
        ).scalars().first()

    if not run:
        raise HTTPException(status_code=404, detail="Run an AOI analysis first before querying the AI assistant.")

    imagery = db.get(ImageryAsset, run.imagery_asset_id) if run.imagery_asset_id else None
    recon = db.get(Reconstruction3D, run.reconstruction_id) if run.reconstruction_id else None

    context = build_grounded_context_summary(
        aoi={
            "id": area.id,
            "name": area.name,
            "area_sqm": area.area_sqm,
            "centroid_lat": area.centroid_lat,
            "centroid_lon": area.centroid_lon,
        },
        imagery={
            "provider": imagery.provider if imagery else "unknown",
            "zoom_level": imagery.zoom_level if imagery else 19,
            "resolution_m_per_px": imagery.resolution_m_per_px if imagery else 0.3,
            "tile_count": imagery.tile_count if imagery else 0,
        },
        cv_result={"execution_backend": run.execution_backend, **run.summary_metrics_json},
        safety=run.safety_assessment_json,
        osm_context={"unavailable_fields": run.summary_metrics_json.get("unavailable_fields", [])},
        twin_3d=recon.scene_payload_json if recon else {},
    )
    return await generate_llm_reasoning(context, payload.question)


class SignAssetRequest(BaseModel):
    scope: str
    resource: str
    base_path: str
    extra_params: dict[str, str] | None = None


@router.post("/files/sign")
def issue_signed_asset_url(
    payload: SignAssetRequest,
    user: User = Depends(get_current_user),
):
    """Issue a short-lived resource-scoped URL signature without exposing long-lived JWTs."""
    signed = sign_asset_url(
        base_path=payload.base_path,
        user_id=user.id,
        scope=payload.scope,
        resource=payload.resource,
        extra_params=payload.extra_params,
    )
    return {"signed_url": signed, "expires_in_seconds": get_settings().ASSET_SIGNING_TTL_SECONDS}


@router.get("/analysis/runs/{run_id}/report")
def download_report(
    run_id: str,
    format: str = Query(default="markdown", pattern="^(json|markdown|html)$"),
    sig: str | None = Query(default=None),
    token: str | None = Query(default=None),
    creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
):
    user = resolve_scoped_asset_user(
        scope="report",
        resource=run_id,
        sig=sig,
        legacy_token=token,
        creds=creds,
        db=db,
    )
    run = db.get(AnalysisResult, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Analysis result not found")
    area = db.get(GeographicArea, run.area_id)
    if area:
        ensure_project_access(db, area.project_id, user, write=False)
    img = db.get(ImageryAsset, run.imagery_asset_id) if run.imagery_asset_id else None
    rec = db.get(Reconstruction3D, run.reconstruction_id) if run.reconstruction_id else None
    data = _serialize_run(run, area=area, imagery=img, recon=rec, viewer_user_id=user.id)

    if format == "json":
        return data
    if format == "html":
        return HTMLResponse(
            content=render_html_report(data),
            headers={"Content-Disposition": f'attachment; filename="geotwin-report-{run_id[:8]}.html"'},
        )
    return PlainTextResponse(
        content=render_markdown_report(data),
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="geotwin-report-{run_id[:8]}.md"'},
    )


@router.get("/analysis/runs/{run_id}/mesh")
def download_mesh(
    run_id: str,
    sig: str | None = Query(default=None),
    token: str | None = Query(default=None),
    creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
):
    user = resolve_scoped_asset_user(
        scope="mesh",
        resource=run_id,
        sig=sig,
        legacy_token=token,
        creds=creds,
        db=db,
    )
    run = db.get(AnalysisResult, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Analysis result not found")
    area = db.get(GeographicArea, run.area_id)
    if area:
        ensure_project_access(db, area.project_id, user, write=False)
    recon = db.get(Reconstruction3D, run.reconstruction_id) if run.reconstruction_id else None
    if not recon or not recon.mesh_storage_uri:
        raise HTTPException(status_code=404, detail="3D glTF mesh not available for this run")
    local_mesh, s3_url = AssetStorageService().resolve_download_target(recon.mesh_storage_uri)
    if s3_url:
        return RedirectResponse(url=s3_url, status_code=307)
    if not local_mesh:
        raise HTTPException(status_code=404, detail="Mesh file not found on external storage")
    return FileResponse(local_mesh, media_type="model/gltf-binary", filename=f"geotwin-{run_id[:8]}.glb")


@router.get("/files/artifact")
def get_artifact_image(
    path: str = Query(...),
    sig: str | None = Query(default=None),
    token: str | None = Query(default=None),
    creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
):
    resolve_scoped_asset_user(
        scope="artifact",
        resource=path,
        sig=sig,
        legacy_token=token,
        creds=creds,
        db=db,
    )
    target, s3_url = AssetStorageService().resolve_download_target(path)
    if s3_url:
        return RedirectResponse(url=s3_url, status_code=307)
    if not target:
        raise HTTPException(status_code=404, detail="Artifact not found")
    return FileResponse(target)
