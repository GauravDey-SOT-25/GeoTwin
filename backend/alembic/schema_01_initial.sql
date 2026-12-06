-- ============================================================================
-- GeoTwin 3D — MySQL 8.0+ (InnoDB) Spatial Database Schema
-- Database: geospatial_intelligence
-- Execute directly in MySQL Workbench (Cmd+Shift+Enter) or mysql CLI.
-- ============================================================================

CREATE DATABASE IF NOT EXISTS geospatial_intelligence
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE geospatial_intelligence;

-- ----------------------------------------------------------------------------
-- 1. users
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS users (
  id CHAR(36) NOT NULL,
  email VARCHAR(255) NOT NULL,
  full_name VARCHAR(200) NOT NULL,
  organization VARCHAR(200) NULL,
  role ENUM('analyst', 'admin', 'viewer') NOT NULL DEFAULT 'analyst',
  is_active TINYINT(1) NOT NULL DEFAULT 1,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_users_email (email)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- 2. projects
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS projects (
  id CHAR(36) NOT NULL,
  user_id CHAR(36) NOT NULL,
  name VARCHAR(200) NOT NULL,
  description TEXT NULL,
  center_point POINT NOT NULL SRID 4326,
  center_lat DOUBLE NOT NULL,
  center_lon DOUBLE NOT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_projects_user_id (user_id),
  SPATIAL INDEX sp_idx_projects_center (center_point),
  CONSTRAINT fk_projects_user
    FOREIGN KEY (user_id) REFERENCES users (id)
    ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT chk_projects_lat CHECK (center_lat BETWEEN -90.0 AND 90.0),
  CONSTRAINT chk_projects_lon CHECK (center_lon BETWEEN -180.0 AND 180.0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- 3. geographic_areas
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS geographic_areas (
  id CHAR(36) NOT NULL,
  project_id CHAR(36) NOT NULL,
  name VARCHAR(200) NOT NULL,
  source ENUM('user_drawn', 'osm_selected', 'coordinate_box') NOT NULL DEFAULT 'user_drawn',
  boundary POLYGON NOT NULL SRID 4326,
  centroid_point POINT NOT NULL SRID 4326,
  area_sqm DOUBLE NOT NULL,
  centroid_lat DOUBLE NOT NULL,
  centroid_lon DOUBLE NOT NULL,
  bbox_json JSON NOT NULL,
  notes TEXT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_areas_project_id (project_id),
  SPATIAL INDEX sp_idx_areas_boundary (boundary),
  SPATIAL INDEX sp_idx_areas_centroid (centroid_point),
  CONSTRAINT fk_areas_project
    FOREIGN KEY (project_id) REFERENCES projects (id)
    ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT chk_areas_positive_area CHECK (area_sqm > 0.0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- 4. imagery_assets (metadata + external storage URI references)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS imagery_assets (
  id CHAR(36) NOT NULL,
  area_id CHAR(36) NOT NULL,
  provider VARCHAR(120) NOT NULL,
  zoom_level INT NOT NULL,
  tile_count INT NOT NULL,
  resolution_m_per_px DOUBLE NOT NULL,
  width_px INT NOT NULL,
  height_px INT NOT NULL,
  crs VARCHAR(64) NOT NULL DEFAULT 'EPSG:3857',
  footprint POLYGON NOT NULL SRID 4326,
  bounds_json JSON NOT NULL,
  storage_backend ENUM('local_fs', 's3', 'gcs', 'minio') NOT NULL DEFAULT 'local_fs',
  mosaic_geotiff_uri VARCHAR(1024) NOT NULL,
  mosaic_preview_uri VARCHAR(1024) NOT NULL,
  tiles_dir_uri VARCHAR(1024) NULL,
  file_size_bytes BIGINT NULL,
  checksum_sha256 CHAR(64) NULL,
  attribution TEXT NOT NULL,
  metadata_json JSON NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_imagery_area_id (area_id),
  SPATIAL INDEX sp_idx_imagery_footprint (footprint),
  CONSTRAINT fk_imagery_area
    FOREIGN KEY (area_id) REFERENCES geographic_areas (id)
    ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- 5. model_registry (ML/CV & LLM model versioning + licensing attribution)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS model_registry (
  id CHAR(36) NOT NULL,
  name VARCHAR(150) NOT NULL,
  hf_model_id VARCHAR(200) NOT NULL,
  dataset_id VARCHAR(200) NOT NULL,
  version VARCHAR(64) NOT NULL,
  framework ENUM('onnxruntime', 'pytorch_mps', 'pytorch_cpu', 'huggingface_llm') NOT NULL,
  artifact_uri VARCHAR(1024) NOT NULL,
  license VARCHAR(120) NOT NULL,
  attribution TEXT NOT NULL,
  metrics_json JSON NULL,
  is_active TINYINT(1) NOT NULL DEFAULT 1,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_model_hf_id (hf_model_id),
  UNIQUE KEY uq_model_name_version (name, version)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- 6. reconstruction_3d (3D digital twin geometry metadata + external glTF URI)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS reconstruction_3d (
  id CHAR(36) NOT NULL,
  area_id CHAR(36) NOT NULL,
  analysis_id CHAR(36) NULL,
  scene_bounds POLYGON NOT NULL SRID 4326,
  reference_elevation_m DOUBLE NOT NULL DEFAULT 0.0,
  elevation_provenance ENUM('measured', 'documented', 'inferred', 'unavailable') NOT NULL DEFAULT 'unavailable',
  building_count INT NOT NULL DEFAULT 0,
  mesh_format ENUM('glb', 'gltf', 'obj', '3dtiles') NOT NULL DEFAULT 'glb',
  mesh_storage_uri VARCHAR(1024) NULL,
  mesh_size_bytes BIGINT NULL,
  mesh_checksum_sha256 CHAR(64) NULL,
  scene_payload_json JSON NOT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_recon_area_id (area_id),
  KEY idx_recon_analysis_id (analysis_id),
  SPATIAL INDEX sp_idx_recon_bounds (scene_bounds),
  CONSTRAINT fk_recon_area
    FOREIGN KEY (area_id) REFERENCES geographic_areas (id)
    ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- 7. analysis_results (CV, safety, egress corridor LINESTRING, LLM reports)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS analysis_results (
  id CHAR(36) NOT NULL,
  area_id CHAR(36) NOT NULL,
  imagery_asset_id CHAR(36) NULL,
  reconstruction_id CHAR(36) NULL,
  model_registry_id CHAR(36) NULL,
  status ENUM('pending', 'running', 'completed', 'failed') NOT NULL DEFAULT 'completed',
  execution_backend VARCHAR(64) NOT NULL,
  primary_egress_line LINESTRING NOT NULL SRID 4326,
  has_documented_egress TINYINT(1) NOT NULL DEFAULT 0,
  summary_metrics_json JSON NOT NULL,
  safety_assessment_json JSON NOT NULL,
  llm_report_json JSON NOT NULL,
  mask_preview_uri VARCHAR(1024) NULL,
  probability_preview_uri VARCHAR(1024) NULL,
  error_message TEXT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_analysis_area_id (area_id),
  KEY idx_analysis_imagery_id (imagery_asset_id),
  KEY idx_analysis_recon_id (reconstruction_id),
  KEY idx_analysis_model_id (model_registry_id),
  SPATIAL INDEX sp_idx_analysis_egress (primary_egress_line),
  CONSTRAINT fk_analysis_area
    FOREIGN KEY (area_id) REFERENCES geographic_areas (id)
    ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT fk_analysis_imagery
    FOREIGN KEY (imagery_asset_id) REFERENCES imagery_assets (id)
    ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT fk_analysis_recon
    FOREIGN KEY (reconstruction_id) REFERENCES reconstruction_3d (id)
    ON DELETE SET NULL ON UPDATE CASCADE,
  CONSTRAINT fk_analysis_model
    FOREIGN KEY (model_registry_id) REFERENCES model_registry (id)
    ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- 8. buildings (MULTIPOLYGON footprints + POINT centroids + provenance tags)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS buildings (
  id CHAR(36) NOT NULL,
  area_id CHAR(36) NOT NULL,
  analysis_id CHAR(36) NULL,
  label VARCHAR(200) NOT NULL,
  source_type ENUM('cv_detected', 'osm_documented', 'fused') NOT NULL,
  footprint MULTIPOLYGON NOT NULL SRID 4326,
  centroid_point POINT NOT NULL SRID 4326,
  area_sqm DOUBLE NOT NULL,
  perimeter_m DOUBLE NOT NULL,
  confidence DOUBLE NULL,
  height_m DOUBLE NULL,
  height_provenance ENUM('measured', 'documented', 'inferred', 'unavailable') NOT NULL DEFAULT 'unavailable',
  levels INT NULL,
  roof_shape VARCHAR(64) NULL,
  ground_elevation_m DOUBLE NULL,
  osm_id VARCHAR(64) NULL,
  properties_json JSON NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_buildings_area_id (area_id),
  KEY idx_buildings_analysis_id (analysis_id),
  KEY idx_buildings_osm_id (osm_id),
  SPATIAL INDEX sp_idx_buildings_footprint (footprint),
  SPATIAL INDEX sp_idx_buildings_centroid (centroid_point),
  CONSTRAINT fk_buildings_area
    FOREIGN KEY (area_id) REFERENCES geographic_areas (id)
    ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT fk_buildings_analysis
    FOREIGN KEY (analysis_id) REFERENCES analysis_results (id)
    ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- Default seed records (safe / idempotent)
-- ----------------------------------------------------------------------------
INSERT IGNORE INTO users (id, email, full_name, organization, role)
VALUES (
  '00000000-0000-0000-0000-000000000001',
  'analyst@geotwin.local',
  'Default Geospatial Analyst',
  'GeoTwin Research Workspace',
  'analyst'
);

INSERT IGNORE INTO model_registry (
  id, name, hf_model_id, dataset_id, version, framework, artifact_uri, license, attribution, is_active
)
VALUES (
  '10000000-0000-0000-0000-000000000001',
  'dinov3s-buildings-base',
  'hotosm/dinov3s-buildings',
  'hotosm/vhr-building-segmentation',
  '1.0.0',
  'onnxruntime',
  'hf://hotosm/dinov3s-buildings/model.onnx',
  'CC-BY-4.0 / ODbL',
  'Humanitarian OpenStreetMap Team (HOT) / kshitijrajsharma (CC-BY-4.0); OSM labels (ODbL 1.0)',
  1
);
