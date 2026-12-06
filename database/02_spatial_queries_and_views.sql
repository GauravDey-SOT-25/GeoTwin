-- ============================================================================
-- GeoTwin 3D — MySQL 8.0+ Spatial Views & Workbench Analytical Queries
-- ============================================================================

USE geospatial_intelligence;

-- View: Geographic Areas with GeoJSON and latest analysis metrics
CREATE OR REPLACE VIEW v_geographic_area_overview AS
SELECT
  ga.id AS area_id,
  ga.name AS area_name,
  ga.source AS area_source,
  ga.area_sqm,
  ga.centroid_lat,
  ga.centroid_lon,
  ST_AsGeoJSON(ga.boundary) AS boundary_geojson,
  p.id AS project_id,
  p.name AS project_name,
  u.email AS owner_email,
  (SELECT COUNT(*) FROM buildings b WHERE b.area_id = ga.id) AS total_building_records,
  (SELECT COUNT(*) FROM imagery_assets ia WHERE ia.area_id = ga.id) AS imagery_asset_count,
  (SELECT COUNT(*) FROM analysis_results ar WHERE ar.area_id = ga.id) AS analysis_run_count,
  ga.created_at
FROM geographic_areas ga
JOIN projects p ON p.id = ga.project_id
JOIN users u ON u.id = p.user_id;

-- View: Building Inventory with 3D Height Provenance & Spatial Centroid
CREATE OR REPLACE VIEW v_building_digital_twin_inventory AS
SELECT
  b.id AS building_id,
  b.label,
  b.source_type,
  b.area_sqm,
  b.perimeter_m,
  b.height_m,
  b.height_provenance,
  b.levels,
  b.roof_shape,
  b.ground_elevation_m,
  b.confidence,
  b.osm_id,
  ST_AsGeoJSON(b.footprint) AS footprint_geojson,
  ST_AsText(b.centroid_point, 'axis-order=long-lat') AS centroid_wkt,
  ga.name AS area_name,
  b.created_at
FROM buildings b
JOIN geographic_areas ga ON ga.id = b.area_id;

-- Example Query 1: Find all buildings within 500 meters of a target WGS84 coordinate
-- Note: MySQL 8.0 ST_Distance_Sphere expects POINT in SRID 4326
SELECT
  b.id,
  b.label,
  b.area_sqm,
  b.height_m,
  b.height_provenance,
  ROUND(
    ST_Distance_Sphere(
      b.centroid_point,
      ST_GeomFromText('POINT(-122.0841 37.4220)', 4326, 'axis-order=long-lat')
    ), 2
  ) AS distance_meters
FROM buildings b
WHERE ST_Distance_Sphere(
  b.centroid_point,
  ST_GeomFromText('POINT(-122.0841 37.4220)', 4326, 'axis-order=long-lat')
) <= 500
ORDER BY distance_meters ASC;

-- Example Query 2: Spatial containment using Spatial Index (ST_Within)
SELECT
  b.id,
  b.label,
  ga.name AS containing_area
FROM buildings b
JOIN geographic_areas ga
  ON ST_Within(b.centroid_point, ga.boundary);
