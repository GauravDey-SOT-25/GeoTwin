from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[3]
BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(ROOT_DIR / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "GeoTwin 3D Building Intelligence Platform"
    APP_ENV: str = "development"
    API_HOST: str = "127.0.0.1"
    API_PORT: int = 8000
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Security, Auth & Rate Limiting
    APP_SECRET_KEY: str = "dev-local-secret-change-in-staging-and-production"
    JWT_EXPIRY_MINUTES: int = Field(default=480, ge=5, le=10080)
    RATE_LIMIT_PER_MINUTE: int = Field(default=240, ge=10, le=5000)
    AUTH_RATE_LIMIT_PER_MINUTE: int = Field(default=30, ge=5, le=500)
    HEAVY_RATE_LIMIT_PER_MINUTE: int = Field(default=20, ge=2, le=500)
    MAX_REQUEST_BODY_BYTES: int = Field(default=2_097_152, ge=65536, le=20_971_520)
    DEV_DEMO_PASSWORD: str = "GeoTwin!Local2026"

    # MySQL 8.0+ (InnoDB) Configuration
    MYSQL_HOST: str = "127.0.0.1"
    MYSQL_PORT: int = 3306
    MYSQL_USER: str = "root"
    MYSQL_PASSWORD: str = ""
    MYSQL_DATABASE: str = "geospatial_intelligence"
    MYSQL_POOL_SIZE: int = Field(default=10, ge=1, le=50)
    MYSQL_MAX_OVERFLOW: int = Field(default=20, ge=0, le=100)
    MYSQL_POOL_RECYCLE: int = Field(default=1800, ge=60)
    DATABASE_URL: str | None = None

    # External Asset Storage & Caching
    ASSET_STORAGE_BACKEND: str = "local_fs"
    DATA_DIR: Path = BACKEND_DIR / "data"
    MODEL_CACHE_DIR: Path = BACKEND_DIR / "models"
    TILE_CACHE_TTL_SECONDS: int = 86400
    MAX_AOI_AREA_SQ_KM: float = Field(default=2.5, ge=0.001, le=25.0)
    DEFAULT_TILE_ZOOM: int = Field(default=19, ge=15, le=20)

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

    # Computer Vision Model (Hugging Face)
    HF_BUILDING_MODEL_ID: str = "hotosm/dinov3s-buildings"
    HF_TRAINING_DATASET_ID: str = "hotosm/vhr-building-segmentation"
    CV_PROBABILITY_THRESHOLD: float = Field(default=0.4371, ge=0.05, le=0.95)
    CV_TILE_SIZE: int = 256
    CV_TILE_STRIDE: int = 192
    PREFER_MPS: bool = True
    PREFER_ONNX: bool = True

    # Hugging Face LLM Orchestration & Reasoning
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

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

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
