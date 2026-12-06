-- GeoTwin 3D Platform - Phase 3 Performance Indexes
-- Idempotent index creation for MySQL 8.0+ (InnoDB)
USE geospatial_intelligence;

CREATE INDEX idx_projects_user_updated ON projects (user_id, updated_at);
CREATE INDEX idx_areas_project_created ON geographic_areas (project_id, created_at);
CREATE INDEX idx_analysis_area_created ON analysis_results (area_id, created_at);
CREATE INDEX idx_buildings_area_analysis ON buildings (area_id, analysis_id);
