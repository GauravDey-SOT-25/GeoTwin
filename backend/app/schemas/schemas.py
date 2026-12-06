from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator, model_validator
from shapely.geometry import shape


ProvenanceType = Literal["measured", "documented", "inferred", "unavailable"]


class CoordinateQuery(BaseModel):
    latitude: float = Field(..., ge=-90.0, le=90.0, description="WGS84 latitude in decimal degrees")
    longitude: float = Field(..., ge=-180.0, le=180.0, description="WGS84 longitude in decimal degrees")


class UserRegister(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)
    full_name: str = Field(..., min_length=2, max_length=200)
    organization: str | None = Field(default=None, max_length=200)

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        val = v.strip().lower()
        if "@" not in val or "." not in val.split("@")[-1]:
            raise ValueError("Invalid email address format")
        return val


class UserLogin(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)


class UserOut(BaseModel):
    id: str
    email: str
    full_name: str
    organization: str | None
    role: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class CoordinateParseRequest(BaseModel):
    raw_input: str = Field(..., min_length=3, max_length=120)


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    center_lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    center_lon: float | None = Field(default=None, ge=-180.0, le=180.0)


class ProjectOut(BaseModel):
    id: str
    name: str
    description: str | None
    center_lat: float | None
    center_lon: float | None
    created_at: datetime
    updated_at: datetime
    aoi_count: int = 0

    model_config = {"from_attributes": True}


class GeoJSONPolygon(BaseModel):
    type: Literal["Polygon"] = "Polygon"
    coordinates: list[list[list[float]]]

    @model_validator(mode="after")
    def validate_polygon(self) -> "GeoJSONPolygon":
        if not self.coordinates or len(self.coordinates[0]) < 4:
            raise ValueError("Polygon exterior ring must contain at least 4 coordinates (closed ring).")
        for ring in self.coordinates:
            for pt in ring:
                if len(pt) < 2:
                    raise ValueError("Each coordinate must contain [longitude, latitude].")
                lon, lat = pt[0], pt[1]
                if not (-180.0 <= lon <= 180.0) or not (-90.0 <= lat <= 90.0):
                    raise ValueError(f"Coordinate [{lon}, {lat}] out of WGS84 bounds.")
        geom = shape({"type": "Polygon", "coordinates": self.coordinates})
        if not geom.is_valid or geom.area <= 0:
            raise ValueError("Polygon geometry is invalid or self-intersecting.")
        return self


class AOICreate(BaseModel):
    project_id: str
    name: str = Field(..., min_length=1, max_length=200)
    source: Literal["user_drawn", "osm_selected", "coordinate_box"] = "user_drawn"
    geometry: GeoJSONPolygon
    notes: str | None = Field(default=None, max_length=2000)


class AOIUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    geometry: GeoJSONPolygon | None = None
    notes: str | None = Field(default=None, max_length=2000)


class AOIOut(BaseModel):
    id: str
    project_id: str
    name: str
    source: str
    geometry: dict[str, Any]
    area_sqm: float
    centroid_lat: float
    centroid_lon: float
    bbox: dict[str, float]
    notes: str | None
    created_at: datetime


class AnalysisRequest(BaseModel):
    zoom_level: int = Field(default=19, ge=16, le=20)
    probability_threshold: float = Field(default=0.4371, ge=0.1, le=0.9)
    model_variant: Literal["pretrained", "finetuned"] = "pretrained"
    reconstruction_mode: Literal["footprint_extrusion", "lod2_roof_terrain"] = "lod2_roof_terrain"
    include_llm_report: bool = True
    user_query: str | None = Field(default=None, max_length=1500)


class BuildingUpdate(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=200)
    geometry: GeoJSONPolygon | None = None
    height_m: float | None = Field(default=None, ge=1.0, le=500.0)
    roof_shape: str | None = Field(default=None, max_length=64)


class LLMQueryRequest(BaseModel):
    aoi_id: str
    analysis_run_id: str | None = None
    question: str = Field(..., min_length=2, max_length=1500)

    @field_validator("question")
    @classmethod
    def sanitize_question(cls, v: str) -> str:
        return v.strip()


class FineTuneRequest(BaseModel):
    dataset_id: str = "hotosm/vhr-building-segmentation"
    max_train_samples: int = Field(default=64, ge=8, le=2000)
    max_val_samples: int = Field(default=16, ge=4, le=500)
    epochs: int = Field(default=2, ge=1, le=20)
    batch_size: int = Field(default=4, ge=1, le=32)
    learning_rate: float = Field(default=1e-4, ge=1e-6, le=1e-2)
    include_project_aois: bool = True
    project_id: str | None = None
    export_onnx: bool = True
