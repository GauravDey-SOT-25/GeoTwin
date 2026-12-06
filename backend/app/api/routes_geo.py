from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.spatial import User
from app.schemas.schemas import CoordinateParseRequest
from app.services.geocoding import (
    make_coordinate_box_polygon,
    parse_coordinate_string,
    search_places,
    utm_crs_for_lon_lat,
)
from app.services.osm_ingestor import fetch_osm_context
from app.services.spatial_queries import find_areas_containing_point, find_buildings_within_radius_m

router = APIRouter(prefix="/api/geo", tags=["geospatial"])


@router.get("/search")
async def geocode_search(
    q: str = Query(..., min_length=2, max_length=200),
    limit: int = Query(default=6, ge=1, le=10),
    _user: User = Depends(get_current_user),
):
    try:
        results = await search_places(q, limit=limit)
        return {"query": q, "results": results}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Geocoding service error: {exc}") from exc


@router.post("/validate-coords")
def validate_coordinates(
    payload: CoordinateParseRequest,
    box_radius_m: float = Query(default=120.0, ge=20.0, le=600.0),
    _user: User = Depends(get_current_user),
):
    try:
        lat, lon = parse_coordinate_string(payload.raw_input)
        utm = utm_crs_for_lon_lat(lon, lat)
        box_poly = make_coordinate_box_polygon(lat, lon, half_size_m=box_radius_m)
        return {
            "valid": True,
            "latitude": lat,
            "longitude": lon,
            "utm_epsg": utm.to_epsg(),
            "suggested_aoi_polygon": box_poly,
        }
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/osm-context")
async def get_osm_context_around_point(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    radius_m: float = Query(default=120.0, ge=30.0, le=400.0),
    _user: User = Depends(get_current_user),
):
    box_poly = make_coordinate_box_polygon(lat, lon, half_size_m=radius_m)
    coords = box_poly["coordinates"][0]
    lons = [c[0] for c in coords]
    lats = [c[1] for c in coords]
    bbox = {"west": min(lons), "south": min(lats), "east": max(lons), "north": max(lats)}
    ctx = await fetch_osm_context(bbox, box_poly)
    return ctx


@router.get("/spatial/nearby-buildings")
def query_nearby_buildings(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    radius_m: float = Query(default=500.0, ge=10.0, le=10000.0),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Query stored MySQL 8.0+ SRID 4326 building footprints within radius_m using ST_Distance_Sphere."""
    return {
        "center": {"lat": lat, "lon": lon},
        "radius_m": radius_m,
        "buildings": find_buildings_within_radius_m(db, lat=lat, lon=lon, radius_m=radius_m),
        "containing_areas": find_areas_containing_point(db, lat=lat, lon=lon),
    }
