from datetime import datetime, timezone
import uuid
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CHAR,
    DOUBLE,
    Enum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    TIMESTAMP,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import UserDefinedType

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class MySQLGeometry(UserDefinedType):
    """
    Custom SQLAlchemy type for MySQL 8.0+ InnoDB spatial columns (POINT, POLYGON,
    MULTIPOLYGON, LINESTRING) with explicit SRID 4326 and long-lat WKT axis order.
    """

    cache_ok = True

    def __init__(self, geometry_type: str = "GEOMETRY", srid: int = 4326) -> None:
        self.geometry_type = geometry_type.upper()
        self.srid = srid

    def get_col_spec(self, **kw: Any) -> str:
        return f"{self.geometry_type} SRID {self.srid}"

    def bind_expression(self, bindvalue: Any) -> Any:
        return func.ST_GeomFromText(bindvalue, self.srid, "axis-order=long-lat")

    def column_expression(self, col: Any) -> Any:
        return func.ST_AsText(col, "axis-order=long-lat")


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        Index("uq_users_email", "email", unique=True),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    organization: Mapped[str | None] = mapped_column(String(200), nullable=True)
    role: Mapped[str] = mapped_column(Enum("analyst", "admin", "viewer", name="user_role"), nullable=False, default="analyst")
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow, onupdate=utcnow, nullable=False)

    projects: Mapped[list["Project"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        Index("sp_idx_projects_center", "center_point", mysql_prefix="SPATIAL"),
        Index("idx_projects_user_id", "user_id"),
        Index("idx_projects_user_updated", "user_id", "updated_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey("users.id", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
        default="00000000-0000-0000-0000-000000000001",
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    center_point: Mapped[str] = mapped_column(MySQLGeometry("POINT", 4326), nullable=False)
    center_lat: Mapped[float] = mapped_column(DOUBLE(), nullable=False, default=0.0)
    center_lon: Mapped[float] = mapped_column(DOUBLE(), nullable=False, default=0.0)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow, onupdate=utcnow, nullable=False)

    user: Mapped["User"] = relationship(back_populates="projects")
    areas: Mapped[list["GeographicArea"]] = relationship(back_populates="project", cascade="all, delete-orphan")


class GeographicArea(Base):
    __tablename__ = "geographic_areas"
    __table_args__ = (
        Index("sp_idx_areas_boundary", "boundary", mysql_prefix="SPATIAL"),
        Index("sp_idx_areas_centroid", "centroid_point", mysql_prefix="SPATIAL"),
        Index("idx_areas_project_id", "project_id"),
        Index("idx_areas_project_created", "project_id", "created_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("projects.id", ondelete="CASCADE", onupdate="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    source: Mapped[str] = mapped_column(
        Enum("user_drawn", "osm_selected", "coordinate_box", name="area_source"),
        nullable=False,
        default="user_drawn",
    )
    boundary: Mapped[str] = mapped_column(MySQLGeometry("POLYGON", 4326), nullable=False)
    centroid_point: Mapped[str] = mapped_column(MySQLGeometry("POINT", 4326), nullable=False)
    area_sqm: Mapped[float] = mapped_column(DOUBLE(), nullable=False)
    centroid_lat: Mapped[float] = mapped_column(DOUBLE(), nullable=False)
    centroid_lon: Mapped[float] = mapped_column(DOUBLE(), nullable=False)
    bbox_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow, onupdate=utcnow, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="areas")
    imagery_assets: Mapped[list["ImageryAsset"]] = relationship(back_populates="area", cascade="all, delete-orphan")
    buildings: Mapped[list["Building"]] = relationship(back_populates="area", cascade="all, delete-orphan")
    reconstructions: Mapped[list["Reconstruction3D"]] = relationship(back_populates="area", cascade="all, delete-orphan")
    analysis_results: Mapped[list["AnalysisResult"]] = relationship(back_populates="area", cascade="all, delete-orphan")


class ImageryAsset(Base):
    __tablename__ = "imagery_assets"
    __table_args__ = (
        Index("sp_idx_imagery_footprint", "footprint", mysql_prefix="SPATIAL"),
        Index("idx_imagery_area_id", "area_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    area_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("geographic_areas.id", ondelete="CASCADE", onupdate="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(120), nullable=False)
    zoom_level: Mapped[int] = mapped_column(Integer, nullable=False)
    tile_count: Mapped[int] = mapped_column(Integer, nullable=False)
    resolution_m_per_px: Mapped[float] = mapped_column(DOUBLE(), nullable=False)
    width_px: Mapped[int] = mapped_column(Integer, nullable=False)
    height_px: Mapped[int] = mapped_column(Integer, nullable=False)
    crs: Mapped[str] = mapped_column(String(64), nullable=False, default="EPSG:3857")
    footprint: Mapped[str] = mapped_column(MySQLGeometry("POLYGON", 4326), nullable=False)
    bounds_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    storage_backend: Mapped[str] = mapped_column(
        Enum("local_fs", "s3", "gcs", "minio", name="storage_backend_enum"),
        nullable=False,
        default="local_fs",
    )
    mosaic_geotiff_uri: Mapped[str] = mapped_column(String(1024), nullable=False)
    mosaic_preview_uri: Mapped[str] = mapped_column(String(1024), nullable=False)
    tiles_dir_uri: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    file_size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    checksum_sha256: Mapped[str | None] = mapped_column(CHAR(64), nullable=True)
    attribution: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow, nullable=False)

    area: Mapped["GeographicArea"] = relationship(back_populates="imagery_assets")


class ModelRegistry(Base):
    __tablename__ = "model_registry"
    __table_args__ = (
        Index("idx_model_hf_id", "hf_model_id"),
        Index("uq_model_name_version", "name", "version", unique=True),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    hf_model_id: Mapped[str] = mapped_column(String(200), nullable=False)
    dataset_id: Mapped[str] = mapped_column(String(200), nullable=False)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    framework: Mapped[str] = mapped_column(
        Enum("onnxruntime", "pytorch_mps", "pytorch_cpu", "huggingface_llm", name="model_framework"),
        nullable=False,
    )
    artifact_uri: Mapped[str] = mapped_column(String(1024), nullable=False)
    license: Mapped[str] = mapped_column(String(120), nullable=False)
    attribution: Mapped[str] = mapped_column(Text, nullable=False)
    metrics_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow, nullable=False)


class Reconstruction3D(Base):
    __tablename__ = "reconstruction_3d"
    __table_args__ = (
        Index("sp_idx_recon_bounds", "scene_bounds", mysql_prefix="SPATIAL"),
        Index("idx_recon_area_id", "area_id"),
        Index("idx_recon_analysis_id", "analysis_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    area_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("geographic_areas.id", ondelete="CASCADE", onupdate="CASCADE"), nullable=False
    )
    analysis_id: Mapped[str | None] = mapped_column(CHAR(36), nullable=True)
    scene_bounds: Mapped[str] = mapped_column(MySQLGeometry("POLYGON", 4326), nullable=False)
    reference_elevation_m: Mapped[float] = mapped_column(DOUBLE(), nullable=False, default=0.0)
    elevation_provenance: Mapped[str] = mapped_column(
        Enum("measured", "documented", "inferred", "unavailable", name="elev_prov_enum"),
        nullable=False,
        default="unavailable",
    )
    building_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    mesh_format: Mapped[str] = mapped_column(
        Enum("glb", "gltf", "obj", "3dtiles", name="mesh_fmt_enum"), nullable=False, default="glb"
    )
    mesh_storage_uri: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    mesh_size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    mesh_checksum_sha256: Mapped[str | None] = mapped_column(CHAR(64), nullable=True)
    scene_payload_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow, nullable=False)

    area: Mapped["GeographicArea"] = relationship(back_populates="reconstructions")


class AnalysisResult(Base):
    __tablename__ = "analysis_results"
    __table_args__ = (
        Index("sp_idx_analysis_egress", "primary_egress_line", mysql_prefix="SPATIAL"),
        Index("idx_analysis_area_id", "area_id"),
        Index("idx_analysis_imagery_id", "imagery_asset_id"),
        Index("idx_analysis_recon_id", "reconstruction_id"),
        Index("idx_analysis_model_id", "model_registry_id"),
        Index("idx_analysis_area_created", "area_id", "created_at"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    area_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("geographic_areas.id", ondelete="CASCADE", onupdate="CASCADE"), nullable=False
    )
    imagery_asset_id: Mapped[str | None] = mapped_column(
        CHAR(36), ForeignKey("imagery_assets.id", ondelete="SET NULL", onupdate="CASCADE"), nullable=True
    )
    reconstruction_id: Mapped[str | None] = mapped_column(
        CHAR(36), ForeignKey("reconstruction_3d.id", ondelete="SET NULL", onupdate="CASCADE"), nullable=True
    )
    model_registry_id: Mapped[str | None] = mapped_column(
        CHAR(36), ForeignKey("model_registry.id", ondelete="SET NULL", onupdate="CASCADE"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        Enum("pending", "running", "completed", "failed", name="analysis_status_enum"),
        nullable=False,
        default="completed",
    )
    execution_backend: Mapped[str] = mapped_column(String(64), nullable=False)
    primary_egress_line: Mapped[str] = mapped_column(MySQLGeometry("LINESTRING", 4326), nullable=False)
    has_documented_egress: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    summary_metrics_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    safety_assessment_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    llm_report_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    mask_preview_uri: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    probability_preview_uri: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow, nullable=False)

    area: Mapped["GeographicArea"] = relationship(back_populates="analysis_results")


class Building(Base):
    __tablename__ = "buildings"
    __table_args__ = (
        Index("sp_idx_buildings_footprint", "footprint", mysql_prefix="SPATIAL"),
        Index("sp_idx_buildings_centroid", "centroid_point", mysql_prefix="SPATIAL"),
        Index("idx_buildings_area_id", "area_id"),
        Index("idx_buildings_analysis_id", "analysis_id"),
        Index("idx_buildings_osm_id", "osm_id"),
        Index("idx_buildings_area_analysis", "area_id", "analysis_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    area_id: Mapped[str] = mapped_column(
        CHAR(36), ForeignKey("geographic_areas.id", ondelete="CASCADE", onupdate="CASCADE"), nullable=False
    )
    analysis_id: Mapped[str | None] = mapped_column(
        CHAR(36), ForeignKey("analysis_results.id", ondelete="SET NULL", onupdate="CASCADE"), nullable=True
    )
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    source_type: Mapped[str] = mapped_column(
        Enum("cv_detected", "osm_documented", "fused", name="bldg_source_enum"), nullable=False
    )
    footprint: Mapped[str] = mapped_column(MySQLGeometry("MULTIPOLYGON", 4326), nullable=False)
    centroid_point: Mapped[str] = mapped_column(MySQLGeometry("POINT", 4326), nullable=False)
    area_sqm: Mapped[float] = mapped_column(DOUBLE(), nullable=False)
    perimeter_m: Mapped[float] = mapped_column(DOUBLE(), nullable=False)
    confidence: Mapped[float | None] = mapped_column(DOUBLE(), nullable=True)
    height_m: Mapped[float | None] = mapped_column(DOUBLE(), nullable=True)
    height_provenance: Mapped[str] = mapped_column(
        Enum("measured", "documented", "inferred", "unavailable", name="bldg_h_prov_enum"),
        nullable=False,
        default="unavailable",
    )
    levels: Mapped[int | None] = mapped_column(Integer, nullable=True)
    roof_shape: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ground_elevation_m: Mapped[float | None] = mapped_column(DOUBLE(), nullable=True)
    osm_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    properties_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow, nullable=False)

    area: Mapped["GeographicArea"] = relationship(back_populates="buildings")


class AsyncJob(Base):
    __tablename__ = "async_jobs"
    __table_args__ = (
        Index("idx_async_jobs_user_status", "user_id", "status"),
        Index("idx_async_jobs_target", "target_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    job_id: Mapped[str] = mapped_column(CHAR(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str | None] = mapped_column(
        CHAR(36), ForeignKey("users.id", ondelete="SET NULL", onupdate="CASCADE"), nullable=True
    )
    job_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[str] = mapped_column(CHAR(36), nullable=False)
    status: Mapped[str] = mapped_column(
        Enum("queued", "running", "completed", "failed", "cancelled", name="async_job_status"),
        nullable=False,
        default="queued",
    )
    stage: Mapped[str] = mapped_column(String(64), nullable=False, default="queued")
    progress_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    message: Mapped[str] = mapped_column(Text, nullable=False, default="Job queued")
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    payload_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    result_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMP, default=utcnow, onupdate=utcnow, nullable=False)
