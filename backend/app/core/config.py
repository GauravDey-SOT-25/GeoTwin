from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import quote_plus
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[3]
BACKEND_DIR = Path(__file__).resolve().parents[2]

_DEFAULT_DEV_SECRET = "dev-local-secret-change-in-staging-and-production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(ROOT_DIR / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "GeoTwin 3D Building Intelligence Platform"
    APP_ENV: Literal["development", "staging", "production"] = "development"
    API_HOST: str = "127.0.0.1"
    API_PORT: int = 8000
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"
    TRUSTED_HOSTS: str = "*"
    FORCE_HTTPS: bool = False
    LOG_FORMAT: Literal["text", "json"] = "text"

    # Security, Auth & Scoped Signed Asset URLs
    SINGLE_USER_MODE: bool = True
    APP_SECRET_KEY: str = _DEFAULT_DEV_SECRET
    JWT_EXPIRY_MINUTES: int = Field(default=480, ge=5, le=10080)
    ASSET_SIGNING_TTL_SECONDS: int = Field(default=120, ge=30, le=900)
    RATE_LIMIT_PER_MINUTE: int = Field(default=240, ge=10, le=5000)
    AUTH_RATE_LIMIT_PER_MINUTE: int = Field(default=30, ge=5, le=500)
    HEAVY_RATE_LIMIT_PER_MINUTE: int = Field(default=20, ge=2, le=500)
    MAX_REQUEST_BODY_BYTES: int = Field(default=2_097_152, ge=65536, le=20_971_520)
    DEV_DEMO_PASSWORD: str = "GeoTwin!Local2026"

    # Async Worker Execution
    JOB_EXECUTION_MODE: Literal["in_process", "external_worker"] = "in_process"
    WORKER_POLL_INTERVAL_SECONDS: float = Field(default=1.5, ge=0.2, le=30.0)
    WORKER_JOB_TIMEOUT_SECONDS: int = Field(default=600, ge=30, le=3600)

    # MySQL 8.0+ (InnoDB) Configuration
    MYSQL_HOST: str = "127.0.0.1"
    MYSQL_PORT: int = 3306
    MYSQL_USER: str = "root"
    MYSQL_PASSWORD: str = ""
    MYSQL_DATABASE: str = "geospatial_intelligence"
    MYSQL_SSL_CA: str | None = None
    MYSQL_SSL_REQUIRE: bool = False
    MYSQL_POOL_SIZE: int = Field(default=10, ge=1, le=50)
    MYSQL_MAX_OVERFLOW: int = Field(default=20, ge=0, le=100)
    MYSQL_POOL_RECYCLE: int = Field(default=1800, ge=60)
    DATABASE_URL: str | None = None

    # External Asset Storage, Retention & Caching
    ASSET_STORAGE_BACKEND: Literal["local_fs", "s3", "gcs", "minio"] = "local_fs"
    DATA_DIR: Path = BACKEND_DIR / "data"
    MODEL_CACHE_DIR: Path = BACKEND_DIR / "models"
    TILE_CACHE_TTL_SECONDS: int = 86400
    ASSET_RETENTION_DAYS: int = Field(default=30, ge=1, le=3650)
    CACHE_MAX_SIZE_MB: int = Field(default=2048, ge=128, le=51200)
    MAX_AOI_AREA_SQ_KM: float = Field(default=2.5, ge=0.001, le=25.0)
    DEFAULT_TILE_ZOOM: int = Field(default=19, ge=15, le=20)

    # Optional S3-Compatible / Cloud Object Storage (S3, Cloudflare R2, MinIO, GCS HMAC)
    S3_BUCKET: str = ""
    S3_REGION: str = "auto"
    S3_ENDPOINT_URL: str = ""
    S3_ACCESS_KEY_ID: str = ""
    S3_SECRET_ACCESS_KEY: str = ""
    S3_PREFIX: str = "geotwin/"

    # Satellite & Geospatial Providers
    SATELLITE_TILE_URL: str = (
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
    )
    SATELLITE_PROVIDER_NAME: str = "Esri World Imagery"
    TERRAIN_TILE_URL: str = (
        "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
    )
    OVERPASS_API_URL: str = "https://overpass-api.de/api/interpreter"
    NOMINATIM_API_URL: str = "https://nominatim.openstreetmap.org"
    GEOCODER_USER_AGENT: str = "GeoTwin3D-ResearchPlatform/1.0"

    # Computer Vision Model (Hugging Face & Cross-Platform ONNX Runtime)
    HF_BUILDING_MODEL_ID: str = "hotosm/dinov3s-buildings"
    HF_TRAINING_DATASET_ID: str = "hotosm/vhr-building-segmentation"
    CV_PROBABILITY_THRESHOLD: float = Field(default=0.4371, ge=0.05, le=0.95)
    CV_TILE_SIZE: int = 256
    CV_TILE_STRIDE: int = 192
    ONNX_EXECUTION_PROVIDER: Literal["auto", "cpu", "cuda", "coreml"] = "auto"
    ONNX_INTRA_OP_THREADS: int = Field(default=0, ge=0, le=64)
    PREFER_CUDA: bool = True
    PREFER_MPS: bool = True
    PREFER_ONNX: bool = True

    # Hugging Face LLM Orchestration & Reasoning (optional when HF_TOKEN absent)
    HF_TOKEN: str = ""
    HF_LLM_MODEL_ID: str = "Qwen/Qwen2.5-1.5B-Instruct"
    LLM_USE_LOCAL_FALLBACK: bool = False
    LLM_MAX_NEW_TOKENS: int = 768

    @property
    def sqlalchemy_database_url(self) -> str:
        if self.DATABASE_URL:
            return self.DATABASE_URL
        user = quote_plus(self.MYSQL_USER)
        pwd = quote_plus(self.MYSQL_PASSWORD) if self.MYSQL_PASSWORD else ""
        auth = f"{user}:{pwd}" if pwd else user
        return f"mysql+pymysql://{auth}@{self.MYSQL_HOST}:{self.MYSQL_PORT}/{self.MYSQL_DATABASE}?charset=utf8mb4"

    @property
    def sqlalchemy_server_url(self) -> str:
        user = quote_plus(self.MYSQL_USER)
        pwd = quote_plus(self.MYSQL_PASSWORD) if self.MYSQL_PASSWORD else ""
        auth = f"{user}:{pwd}" if pwd else user
        return f"mysql+pymysql://{auth}@{self.MYSQL_HOST}:{self.MYSQL_PORT}/?charset=utf8mb4"

    @model_validator(mode="after")
    def _resolve_relative_dirs(self) -> "Settings":
        if not self.DATA_DIR.is_absolute():
            self.DATA_DIR = (BACKEND_DIR / self.DATA_DIR).resolve()
        if not self.MODEL_CACHE_DIR.is_absolute():
            self.MODEL_CACHE_DIR = (BACKEND_DIR / self.MODEL_CACHE_DIR).resolve()
        return self

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def trusted_hosts_list(self) -> list[str]:
        return [h.strip().lower() for h in self.TRUSTED_HOSTS.split(",") if h.strip()]

    def validate_runtime_security(self) -> None:
        """Fail fast if staging or production runs with weak/default secrets or wildcard CORS."""
        if self.APP_ENV not in ("staging", "production"):
            return
        if (
            self.APP_SECRET_KEY == _DEFAULT_DEV_SECRET
            or "CHANGE_ME" in self.APP_SECRET_KEY
            or len(self.APP_SECRET_KEY) < 32
        ):
            raise ValueError(
                f"APP_ENV={self.APP_ENV} requires a strong non-default APP_SECRET_KEY (>= 32 chars)."
            )
        origins = self.cors_origins_list
        if not origins or "*" in origins:
            raise ValueError(f"APP_ENV={self.APP_ENV} forbids empty or wildcard '*' CORS_ORIGINS.")
        if self.MYSQL_PASSWORD == "password" and not self.DATABASE_URL:
            raise ValueError(f"APP_ENV={self.APP_ENV} forbids default weak MYSQL_PASSWORD.")
        if self.APP_ENV == "production" and self.DEV_DEMO_PASSWORD.strip():
            raise ValueError("APP_ENV=production forbids setting DEV_DEMO_PASSWORD.")
        if self.ASSET_STORAGE_BACKEND in ("s3", "gcs", "minio") and not self.S3_BUCKET.strip():
            raise ValueError(f"ASSET_STORAGE_BACKEND={self.ASSET_STORAGE_BACKEND} requires S3_BUCKET to be set.")

    def ensure_directories(self) -> None:
        for sub in [
            self.DATA_DIR,
            self.DATA_DIR / "tiles",
            self.DATA_DIR / "mosaics",
            self.DATA_DIR / "outputs",
            self.DATA_DIR / "meshes",
            self.DATA_DIR / "reports",
            self.DATA_DIR / "cache",
            self.DATA_DIR / "training",
            self.MODEL_CACHE_DIR,
        ]:
            sub.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings
