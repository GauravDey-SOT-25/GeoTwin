from collections.abc import Generator
from contextlib import contextmanager
import logging
import ssl
from typing import Any
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import QueuePool

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


settings = get_settings()

_connect_args: dict[str, Any] = {}
if settings.MYSQL_SSL_CA:
    _connect_args["ssl"] = {"ca": settings.MYSQL_SSL_CA}
elif settings.MYSQL_SSL_REQUIRE:
    _ssl_ctx = ssl.create_default_context()
    _ssl_ctx.check_hostname = False
    _ssl_ctx.verify_mode = ssl.CERT_NONE
    _connect_args["ssl"] = _ssl_ctx

engine = create_engine(
    settings.sqlalchemy_database_url,
    poolclass=QueuePool,
    pool_size=settings.MYSQL_POOL_SIZE,
    max_overflow=settings.MYSQL_MAX_OVERFLOW,
    pool_recycle=settings.MYSQL_POOL_RECYCLE,
    pool_pre_ping=True,
    connect_args=_connect_args,
    echo=False,
    future=True,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    except SQLAlchemyError:
        db.rollback()
        raise
    finally:
        db.close()


@contextmanager
def transaction_scope() -> Generator[Session, None, None]:
    """Explicit transaction context manager with automatic commit/rollback."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def init_db() -> None:
    """
    Ensure MySQL database `geospatial_intelligence` exists (in development), verify InnoDB
    schema tables, and seed base registry records (dev demo users ONLY in development).
    """
    from app.models import spatial  # noqa: F401

    if not settings.DATABASE_URL and settings.APP_ENV == "development":
        server_engine = create_engine(
            settings.sqlalchemy_server_url,
            pool_pre_ping=True,
            connect_args=_connect_args,
            future=True,
        )
        try:
            with server_engine.begin() as conn:
                conn.execute(
                    text(
                        f"CREATE DATABASE IF NOT EXISTS `{settings.MYSQL_DATABASE}` "
                        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
                    )
                )
        finally:
            server_engine.dispose()

    with engine.connect() as conn:
        alembic_present = conn.execute(
            text(
                "SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'alembic_version'"
            )
        ).scalar_one()
    if not alembic_present:
        Base.metadata.create_all(bind=engine)
    _seed_defaults()
    logger.info(
        "MySQL 8.0+ (InnoDB) schema verified (env=%s, alembic=%s).",
        settings.APP_ENV,
        bool(alembic_present),
    )


def _seed_defaults() -> None:
    from app.core.security import hash_password
    from app.models.spatial import ModelRegistry, User

    with transaction_scope() as db:
        # Strictly seed demo analyst/admin accounts ONLY in local development
        if settings.APP_ENV == "development":
            analyst = db.get(User, "00000000-0000-0000-0000-000000000001")
            if not analyst:
                db.add(
                    User(
                        id="00000000-0000-0000-0000-000000000001",
                        email="analyst@geotwin.local",
                        full_name="Default Geospatial Analyst",
                        organization="GeoTwin Research Workspace",
                        role="analyst",
                        password_hash=hash_password(settings.DEV_DEMO_PASSWORD),
                    )
                )
            elif not analyst.password_hash:
                analyst.password_hash = hash_password(settings.DEV_DEMO_PASSWORD)

            admin = db.get(User, "00000000-0000-0000-0000-000000000002")
            if not admin:
                db.add(
                    User(
                        id="00000000-0000-0000-0000-000000000002",
                        email="admin@geotwin.local",
                        full_name="GeoTwin Platform Admin",
                        organization="GeoTwin Operations",
                        role="admin",
                        password_hash=hash_password(settings.DEV_DEMO_PASSWORD),
                    )
                )

        if not db.get(ModelRegistry, "10000000-0000-0000-0000-000000000001"):
            db.add(
                ModelRegistry(
                    id="10000000-0000-0000-0000-000000000001",
                    name="dinov3s-buildings-base",
                    hf_model_id=settings.HF_BUILDING_MODEL_ID,
                    dataset_id=settings.HF_TRAINING_DATASET_ID,
                    version="1.0.0",
                    framework="onnxruntime",
                    artifact_uri="hf://hotosm/dinov3s-buildings/model.onnx",
                    license="CC-BY-4.0 / ODbL",
                    attribution=(
                        "Humanitarian OpenStreetMap Team (HOT) / kshitijrajsharma (CC-BY-4.0); "
                        "OSM labels (ODbL 1.0)"
                    ),
                    is_active=True,
                )
            )


def get_pool_metrics() -> dict[str, Any]:
    try:
        pool = engine.pool
        return {
            "pool_size": pool.size(),
            "checked_in": pool.checkedin(),
            "checked_out": pool.checkedout(),
            "overflow": pool.overflow(),
        }
    except Exception:
        return {}


def check_db_health() -> dict:
    try:
        active_settings = get_settings()
        with engine.connect() as conn:
            ver = conn.execute(text("SELECT VERSION();")).scalar_one()
            db_name = conn.execute(text("SELECT DATABASE();")).scalar_one()
            eng = conn.execute(text("SELECT @@default_storage_engine;")).scalar_one()
            cipher_row = conn.execute(text("SHOW SESSION STATUS LIKE 'Ssl_cipher';")).fetchone()
            ssl_ver_row = conn.execute(text("SHOW SESSION STATUS LIKE 'Ssl_version';")).fetchone()
            req_row = conn.execute(text("SHOW VARIABLES LIKE 'require_secure_transport';")).fetchone()
        ssl_cipher = str(cipher_row[1]) if cipher_row and len(cipher_row) > 1 and cipher_row[1] else None
        ssl_version = str(ssl_ver_row[1]) if ssl_ver_row and len(ssl_ver_row) > 1 and ssl_ver_row[1] else None
        req_secure = str(req_row[1]) if req_row and len(req_row) > 1 and req_row[1] else None
        return {
            "status": "connected",
            "engine": str(eng),
            "database": str(db_name),
            "mysql_version": str(ver),
            "tls_configured": bool(active_settings.MYSQL_SSL_CA or active_settings.MYSQL_SSL_REQUIRE),
            "tls_active": bool(ssl_cipher),
            "tls_ca_verified": bool(active_settings.MYSQL_SSL_CA),
            "ssl_version": ssl_version,
            "ssl_cipher": ssl_cipher,
            "require_secure_transport": req_secure,
        }
    except Exception as exc:
        return {"status": "error", "detail": str(exc)}
