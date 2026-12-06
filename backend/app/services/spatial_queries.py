from typing import Any
from sqlalchemy import text
from sqlalchemy.orm import Session


def find_buildings_within_radius_m(
    db: Session,
    lat: float,
    lon: float,
    radius_m: float = 500.0,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """
    Execute a MySQL 8.0+ spatial radius query using ST_Distance_Sphere and SRID 4326 POINT.
    """
    sql = text(
        """
        SELECT
          b.id,
          b.area_id,
          b.label,
          b.source_type,
          b.area_sqm,
          b.height_m,
          b.height_provenance,
          ST_AsGeoJSON(b.footprint) AS footprint_geojson,
          ROUND(
            ST_Distance_Sphere(
              b.centroid_point,
              ST_GeomFromText(:pt_wkt, 4326, 'axis-order=long-lat')
            ), 2
          ) AS distance_m
        FROM buildings b
        WHERE ST_Distance_Sphere(
          b.centroid_point,
          ST_GeomFromText(:pt_wkt, 4326, 'axis-order=long-lat')
        ) <= :radius_m
        ORDER BY distance_m ASC
        LIMIT :limit_val
        """
    )
    pt_wkt = f"POINT({lon} {lat})"
    rows = db.execute(sql, {"pt_wkt": pt_wkt, "radius_m": radius_m, "limit_val": limit}).mappings().all()
    return [dict(r) for r in rows]


def find_areas_containing_point(db: Session, lat: float, lon: float) -> list[dict[str, Any]]:
    """
    Use MySQL 8.0+ SPATIAL INDEX + ST_Contains to locate saved geographic_areas
    containing a WGS84 coordinate.
    """
    sql = text(
        """
        SELECT
          ga.id,
          ga.project_id,
          ga.name,
          ga.area_sqm,
          ga.centroid_lat,
          ga.centroid_lon
        FROM geographic_areas ga
        WHERE ST_Contains(
          ga.boundary,
          ST_GeomFromText(:pt_wkt, 4326, 'axis-order=long-lat')
        )
        """
    )
    pt_wkt = f"POINT({lon} {lat})"
    rows = db.execute(sql, {"pt_wkt": pt_wkt}).mappings().all()
    return [dict(r) for r in rows]
