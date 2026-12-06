from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import routes_analysis, routes_auth, routes_geo, routes_health, routes_ml, routes_projects
from app.core.config import get_settings
from app.core.database import init_db
from app.core.middleware import SecurityHeadersAndLimitsMiddleware, configure_logging
from app.services.job_manager import get_job_manager

configure_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    settings.validate_runtime_security()
    settings.ensure_directories()
    try:
        init_db()
        if settings.JOB_EXECUTION_MODE == "in_process":
            recovered = get_job_manager().recover_interrupted_jobs()
            if recovered:
                logger.info("Recovered %d interrupted async job(s) from prior run.", recovered)
    except Exception as exc:
        logger.warning("Database init deferred (ensure MySQL 8.0+ is running): %s", exc)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    settings.validate_runtime_security()
    app = FastAPI(
        title=settings.APP_NAME,
        version="1.2.0",
        description="AI-Powered Geospatial Intelligence & 3D Building Digital Twin Platform",
        lifespan=lifespan,
    )

    app.add_middleware(SecurityHeadersAndLimitsMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    )

    app.include_router(routes_health.router)
    app.include_router(routes_auth.router)
    app.include_router(routes_projects.router)
    app.include_router(routes_geo.router)
    app.include_router(routes_analysis.router)
    app.include_router(routes_ml.router)
    return app


app = create_app()
