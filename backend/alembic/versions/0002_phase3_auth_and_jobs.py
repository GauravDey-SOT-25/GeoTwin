"""Phase 3: add users.password_hash and async_jobs table

Revision ID: 0002_phase3_auth_jobs
Revises: 0001_initial
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_phase3_auth_jobs"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    has_col = conn.execute(
        sa.text(
            "SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'users' AND COLUMN_NAME = 'password_hash'"
        )
    ).scalar_one()
    if not has_col:
        op.add_column("users", sa.Column("password_hash", sa.String(255), nullable=True))

    op.execute(
        sa.text(
            """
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
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS async_jobs;"))
    op.drop_column("users", "password_hash")
