from collections.abc import Generator
from contextlib import contextmanager
import logging
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import QueuePool

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


settings = get_settings()

engine = create_engine(
    settings.sqlalchemy_database_url,
    poolclass=QueuePool,
    pool_size=settings.MYSQL_POOL_SIZE,
    max_overflow=settings.MYSQL_MAX_OVERFLOW,
    pool_recycle=settings.MYSQL_POOL_RECYCLE,
    pool_pre_ping=True,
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
    Ensure MySQL database `geospatial_intelligence` exists, create all InnoDB spatial tables
    if not already present (via MySQL Workbench or Alembic), and seed default records.
    """
    from app.models import spatial  # noqa: F401

    if not settings.DATABASE_URL:
        server_engine = create_engine(settings.sqlalchemy_server_url, pool_pre_ping=True, future=True)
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

    Base.metadata.create_all(bind=engine)
    _seed_defaults()
    logger.info("MySQL 8.0+ (InnoDB) geospatial_intelligence schema verified.")


def _seed_defaults() -> None:
    from app.core.security import hash_password
    from app.models.spatial import ModelRegistry, User

    with transaction_scope() as db:
        analyst = db.get(User, "00000000-0000-0000-0000-000000000001")
        if not analyst:
            analyst = User(
                id="00000000-0000-0000-0000-000000000001",
                email="analyst@geotwin.local",
                full_name="Default Geospatial Analyst",
                organization="GeoTwin Research Workspace",
                role="analyst",
                password_hash=hash_password(settings.DEV_DEMO_PASSWORD) if settings.APP_ENV == "development" else None,
            )
            db.add(analyst)
        elif settings.APP_ENV == "development" and not analyst.password_hash:
            analyst.password_hash = hash_password(settings.DEV_DEMO_PASSWORD)

        if settings.APP_ENV == "development":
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


def check_db_health() -> dict:
    try:
        with engine.connect() as conn:
            ver = conn.execute(text("SELECT VERSION();")).scalar_one()
            db_name = conn.execute(text("SELECT DATABASE();")).scalar_one()
            eng = conn.execute(text("SELECT @@default_storage_engine;")).scalar_one()
        return {
            "status": "connected",
            "engine": str(eng),
            "database": str(db_name),
            "mysql_version": str(ver),
        }
    except Exception as exc:
        return {"status": "error", "detail": str(exc)}
