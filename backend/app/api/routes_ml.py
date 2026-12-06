from datetime import datetime, timezone
import json
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query
from shapely import wkt as shapely_wkt
from shapely.geometry import mapping
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal, get_db
from app.core.security import get_current_user, require_roles
from app.models.spatial import Building, GeographicArea, ImageryAsset, ModelRegistry, User
from app.schemas.schemas import FineTuneRequest
from app.services.job_manager import get_job_manager
from ml.evaluate import evaluate_on_vhr_validation
from ml.finetune import build_region_specific_samples_from_aois, run_finetuning_job
from ml.model_loader import get_model_manager

router = APIRouter(prefix="/api/ml", tags=["ml"])


@router.get("/status")
def ml_status(_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    settings = get_settings()
    mgr = get_model_manager()
    manifest_path = settings.DATA_DIR / "training" / "latest_finetune_manifest.json"
    manifest = None
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            manifest = None

    eval_pre = None
    eval_pre_path = settings.DATA_DIR / "training" / "eval_pretrained_validation.json"
    if eval_pre_path.exists():
        try:
            eval_pre = json.loads(eval_pre_path.read_text(encoding="utf-8"))
        except Exception:
            pass

    registry_rows = db.execute(select(ModelRegistry).order_by(ModelRegistry.created_at.desc())).scalars().all()
    return {
        "model": mgr.get_status(),
        "latest_finetune_manifest": manifest,
        "latest_pretrained_eval": eval_pre,
        "model_registry": [
            {
                "id": m.id,
                "name": m.name,
                "hf_model_id": m.hf_model_id,
                "version": m.version,
                "framework": m.framework,
                "license": m.license,
                "metrics": m.metrics_json,
                "is_active": m.is_active,
            }
            for m in registry_rows
        ],
    }


@router.post("/load-model")
def preload_cv_model(_user: User = Depends(require_roles("admin"))):
    try:
        mgr = get_model_manager()
        mgr.load_onnx_session()
        return {"loaded": True, "status": mgr.get_status()}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to load hotosm/dinov3s-buildings: {exc}") from exc


@router.post("/evaluate")
def evaluate_model(
    model_variant: Literal["pretrained", "finetuned"] = Query(default="pretrained"),
    max_samples: int = Query(default=16, ge=4, le=100),
    split: Literal["validation", "test"] = Query(default="validation"),
    _user: User = Depends(require_roles("admin")),
):
    try:
        return evaluate_on_vhr_validation(
            model_variant=model_variant,
            max_samples=max_samples,
            split=split,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Evaluation failed: {exc}") from exc


def _collect_region_samples(db: Session, payload: FineTuneRequest):
    if not payload.include_project_aois:
        return []
    q = select(GeographicArea)
    if payload.project_id:
        q = q.where(GeographicArea.project_id == payload.project_id)
    areas = db.execute(q).scalars().all()
    aoi_records = []
    for area in areas:
        img = db.execute(
            select(ImageryAsset).where(ImageryAsset.area_id == area.id).order_by(ImageryAsset.created_at.desc())
        ).scalars().first()
        if not img:
            continue
        bldgs = db.execute(select(Building).where(Building.area_id == area.id)).scalars().all()
        if not bldgs:
            continue
        from app.services.storage import AssetStorageService

        local_tiff = AssetStorageService().ensure_local_copy(img.mosaic_geotiff_uri, cache_subdir="training_cache")
        if not local_tiff:
            continue
        aoi_records.append(
            {
                "aoi_id": area.id,
                "mosaic_geotiff_path": str(local_tiff),
                "building_polygons": [mapping(shapely_wkt.loads(b.footprint)) for b in bldgs],
            }
        )
    return build_region_specific_samples_from_aois(aoi_records) if aoi_records else []


def _record_finetuned_model(db: Session, payload: FineTuneRequest, result: dict) -> None:
    version_tag = datetime.now(timezone.utc).strftime("1.0.%Y%m%d%H%M%S")
    db.add(
        ModelRegistry(
            name="dinov3s-buildings-finetuned",
            hf_model_id=payload.dataset_id,
            dataset_id=payload.dataset_id,
            version=version_tag,
            framework="pytorch_mps" if "mps" in str(result.get("device")) else "pytorch_cpu",
            artifact_uri=result.get("exported_onnx") or result.get("saved_checkpoint", ""),
            license="CC-BY-4.0 / ODbL",
            attribution=result.get("attribution", "CC-BY-4.0 / ODbL"),
            metrics_json={
                "baseline_pretrained": result.get("baseline_pretrained_metrics"),
                "finetuned": result.get("finetuned_metrics"),
                "region_samples": result.get("region_specific_samples", 0),
            },
            is_active=True,
        )
    )
    db.commit()


@router.post("/finetune")
def trigger_finetune(
    payload: FineTuneRequest,
    _user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    region_samples = _collect_region_samples(db, payload)
    try:
        result = run_finetuning_job(
            max_train_samples=payload.max_train_samples,
            max_val_samples=payload.max_val_samples,
            epochs=payload.epochs,
            batch_size=payload.batch_size,
            learning_rate=payload.learning_rate,
            region_samples=region_samples,
            export_onnx=payload.export_onnx,
        )
        _record_finetuned_model(db, payload, result)
        return result
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Fine-tuning failed: {exc}") from exc


@router.post("/finetune-async")
def trigger_finetune_async(
    payload: FineTuneRequest,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    jm = get_job_manager()
    job_id = jm.create_job("ml_finetune", payload.dataset_id, user_id=user.id, payload_json=payload.model_dump())

    if get_settings().JOB_EXECUTION_MODE == "external_worker":
        return {"job_id": job_id, "status": "queued", "execution_mode": "external_worker"}

    region_samples = _collect_region_samples(db, payload)

    def _work(progress_cb):
        result = run_finetuning_job(
            max_train_samples=payload.max_train_samples,
            max_val_samples=payload.max_val_samples,
            epochs=payload.epochs,
            batch_size=payload.batch_size,
            learning_rate=payload.learning_rate,
            region_samples=region_samples,
            export_onnx=payload.export_onnx,
            progress_cb=progress_cb,
        )
        session = SessionLocal()
        try:
            _record_finetuned_model(session, payload, result)
        finally:
            session.close()
        return result

    jm.launch_thread_task(job_id, _work)
    return {"job_id": job_id, "status": "queued"}
