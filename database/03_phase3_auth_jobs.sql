-- ============================================================================
-- GeoTwin 3D — Phase 3 Migration: Auth Passwords, RBAC, & Persistent Async Jobs
-- Database: geospatial_intelligence (MySQL 8.0+ InnoDB)
-- ============================================================================

USE geospatial_intelligence;

ALTER TABLE users
  ADD COLUMN IF NOT EXISTS password_hash VARCHAR(255) NULL AFTER role;

CREATE TABLE IF NOT EXISTS async_jobs (
  job_id CHAR(36) NOT NULL,
  user_id CHAR(36) NULL,
  job_type VARCHAR(64) NOT NULL,
  target_id CHAR(36) NOT NULL,
  status ENUM('queued', 'running', 'completed', 'failed', 'cancelled') NOT NULL DEFAULT 'queued',
  stage VARCHAR(64) NOT NULL DEFAULT 'queued',
  progress_pct INT NOT NULL DEFAULT 0,
  message TEXT NOT NULL,
  cancel_requested TINYINT(1) NOT NULL DEFAULT 0,
  retry_count INT NOT NULL DEFAULT 0,
  payload_json JSON NULL,
  result_json JSON NULL,
  error_message TEXT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (job_id),
  KEY idx_async_jobs_user_status (user_id, status),
  KEY idx_async_jobs_target (target_id),
  CONSTRAINT fk_async_jobs_user
    FOREIGN KEY (user_id) REFERENCES users (id)
    ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
