from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session
import torch

from app.core.config import get_settings
from app.core.database import check_db_health, get_db, get_pool_metrics
from app.core.middleware import get_metrics_registry
from app.core.security import require_roles
from app.models.spatial import AsyncJob, User
from app.services.storage import AssetStorageService
from ml.model_loader import get_model_manager

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def health_check():
    settings = get_settings()
    db_info = check_db_health()
    model_info = get_model_manager().get_status()
    return {
        "status": "ok" if db_info.get("status") == "connected" else "degraded",
        "app_name": settings.APP_NAME,
        "environment": settings.APP_ENV,
        "job_execution_mode": settings.JOB_EXECUTION_MODE,
        "database": db_info,
        "ml": model_info,
        "apple_silicon": {
            "torch_version": torch.__version__,
            "mps_built": bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_built()),
            "mps_available": bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_available()),
        },
    }


@router.get("/health/live")
def liveness_probe():
    return {"status": "alive"}


@router.get("/health/ready")
def readiness_probe(response: Response):
    db_info = check_db_health()
    storage_ok = AssetStorageService().is_writable()
    ready = db_info.get("status") == "connected" and storage_ok
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "status": "ready" if ready else "not_ready",
        "database": db_info,
        "storage_writable": storage_ok,
        "pool": get_pool_metrics(),
    }


@router.get("/metrics")
def operational_metrics(
    _admin: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
):
    rows = db.execute(select(AsyncJob.status, func.count(AsyncJob.job_id)).group_by(AsyncJob.status)).all()
    job_counts = {str(st): int(cnt) for st, cnt in rows}
    return {
        "http": get_metrics_registry().snapshot(),
        "db_pool": get_pool_metrics(),
        "async_jobs": job_counts,
        "storage": AssetStorageService().get_disk_usage_summary(),
    }
