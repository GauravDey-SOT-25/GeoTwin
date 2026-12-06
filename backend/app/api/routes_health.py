from fastapi import APIRouter
import torch

from app.core.config import get_settings
from app.core.database import check_db_health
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
        "database": db_info,
        "ml": model_info,
        "apple_silicon": {
            "torch_version": torch.__version__,
            "mps_built": bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_built()),
            "mps_available": bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_available()),
        },
    }
