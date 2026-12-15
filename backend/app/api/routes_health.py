from typing import Literal

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, Field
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


class MasterAdminConfigUpdate(BaseModel):
    cv_probability_threshold: float | None = Field(default=None, ge=0.05, le=0.95)
    default_tile_zoom: int | None = Field(default=None, ge=15, le=20)
    max_aoi_area_sq_km: float | None = Field(default=None, ge=0.05, le=25.0)
    worker_job_timeout_seconds: int | None = Field(default=None, ge=30, le=3600)
    tile_cache_ttl_seconds: int | None = Field(default=None, ge=60, le=604800)
    onnx_execution_provider: Literal["auto", "cpu", "cuda", "coreml"] | None = None
    llm_use_local_fallback: bool | None = None
    llm_max_new_tokens: int | None = Field(default=None, ge=128, le=4096)
    satellite_provider_name: str | None = Field(default=None, min_length=2, max_length=120)


def _serialize_admin_config() -> dict:
    s = get_settings()
    return {
        "system": {
            "app_name": s.APP_NAME,
            "app_env": s.APP_ENV,
            "single_user_mode": s.SINGLE_USER_MODE,
            "log_format": s.LOG_FORMAT,
            "force_https": s.FORCE_HTTPS,
            "cors_origins": s.cors_origins_list,
        },
        "database": {
            "host": s.MYSQL_HOST,
            "port": s.MYSQL_PORT,
            "database": s.MYSQL_DATABASE,
            "pool_size": s.MYSQL_POOL_SIZE,
            "max_overflow": s.MYSQL_MAX_OVERFLOW,
            "mysql_ssl_require": s.MYSQL_SSL_REQUIRE,
            "has_ssl_ca": bool(s.MYSQL_SSL_CA),
            "live_health": check_db_health(),
        },
        "storage": {
            "backend": s.ASSET_STORAGE_BACKEND,
            "data_dir": str(s.DATA_DIR),
            "s3_bucket": s.S3_BUCKET or None,
            "s3_region": s.S3_REGION,
            "s3_endpoint_url": s.S3_ENDPOINT_URL or None,
            "s3_prefix": s.S3_PREFIX,
            "has_s3_credentials": bool(s.S3_ACCESS_KEY_ID and s.S3_SECRET_ACCESS_KEY),
            "cache_max_size_mb": s.CACHE_MAX_SIZE_MB,
            "asset_retention_days": s.ASSET_RETENTION_DAYS,
            "disk_summary": AssetStorageService().get_disk_usage_summary(),
        },
        "worker": {
            "job_execution_mode": s.JOB_EXECUTION_MODE,
            "worker_poll_interval_seconds": s.WORKER_POLL_INTERVAL_SECONDS,
            "worker_job_timeout_seconds": s.WORKER_JOB_TIMEOUT_SECONDS,
        },
        "ml_and_llm": {
            "hf_building_model_id": s.HF_BUILDING_MODEL_ID,
            "hf_training_dataset_id": s.HF_TRAINING_DATASET_ID,
            "cv_probability_threshold": s.CV_PROBABILITY_THRESHOLD,
            "cv_tile_size": s.CV_TILE_SIZE,
            "cv_tile_stride": s.CV_TILE_STRIDE,
            "onnx_execution_provider": s.ONNX_EXECUTION_PROVIDER,
            "prefer_mps": s.PREFER_MPS,
            "prefer_cuda": s.PREFER_CUDA,
            "prefer_onnx": s.PREFER_ONNX,
            "hf_llm_model_id": s.HF_LLM_MODEL_ID,
            "llm_use_local_fallback": s.LLM_USE_LOCAL_FALLBACK,
            "llm_max_new_tokens": s.LLM_MAX_NEW_TOKENS,
            "has_hf_token": bool(s.HF_TOKEN),
            "model_status": get_model_manager().get_status(),
        },
        "geospatial": {
            "satellite_provider_name": s.SATELLITE_PROVIDER_NAME,
            "satellite_tile_url": s.SATELLITE_TILE_URL,
            "terrain_tile_url": s.TERRAIN_TILE_URL,
            "overpass_api_url": s.OVERPASS_API_URL,
            "nominatim_api_url": s.NOMINATIM_API_URL,
            "default_tile_zoom": s.DEFAULT_TILE_ZOOM,
            "max_aoi_area_sq_km": s.MAX_AOI_AREA_SQ_KM,
            "tile_cache_ttl_seconds": s.TILE_CACHE_TTL_SECONDS,
        },
        "security": {
            "jwt_expiry_minutes": s.JWT_EXPIRY_MINUTES,
            "asset_signing_ttl_seconds": s.ASSET_SIGNING_TTL_SECONDS,
            "rate_limit_per_minute": s.RATE_LIMIT_PER_MINUTE,
            "heavy_rate_limit_per_minute": s.HEAVY_RATE_LIMIT_PER_MINUTE,
            "max_request_body_bytes": s.MAX_REQUEST_BODY_BYTES,
        },
    }


@router.get("/admin/config")
def get_master_admin_config(
    _admin: User = Depends(require_roles("admin")),
):
    return _serialize_admin_config()


@router.patch("/admin/config")
def update_master_admin_config(
    payload: MasterAdminConfigUpdate,
    _admin: User = Depends(require_roles("admin")),
):
    s = get_settings()
    if payload.cv_probability_threshold is not None:
        s.CV_PROBABILITY_THRESHOLD = payload.cv_probability_threshold
    if payload.default_tile_zoom is not None:
        s.DEFAULT_TILE_ZOOM = payload.default_tile_zoom
    if payload.max_aoi_area_sq_km is not None:
        s.MAX_AOI_AREA_SQ_KM = payload.max_aoi_area_sq_km
    if payload.worker_job_timeout_seconds is not None:
        s.WORKER_JOB_TIMEOUT_SECONDS = payload.worker_job_timeout_seconds
    if payload.tile_cache_ttl_seconds is not None:
        s.TILE_CACHE_TTL_SECONDS = payload.tile_cache_ttl_seconds
    if payload.onnx_execution_provider is not None and payload.onnx_execution_provider != s.ONNX_EXECUTION_PROVIDER:
        s.ONNX_EXECUTION_PROVIDER = payload.onnx_execution_provider
        get_model_manager().reset_sessions()
    if payload.llm_use_local_fallback is not None:
        s.LLM_USE_LOCAL_FALLBACK = payload.llm_use_local_fallback
    if payload.llm_max_new_tokens is not None:
        s.LLM_MAX_NEW_TOKENS = payload.llm_max_new_tokens
    if payload.satellite_provider_name is not None:
        s.SATELLITE_PROVIDER_NAME = payload.satellite_provider_name.strip()
    return _serialize_admin_config()
