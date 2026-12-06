"""Phase 3: add composite B-tree performance indexes on hot query paths

Revision ID: 0003_phase3_perf_indexes
Revises: 0002_phase3_auth_jobs
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa

revision = "0003_phase3_perf_indexes"
down_revision = "0002_phase3_auth_jobs"
branch_labels = None
depends_on = None


_INDEXES = [
    ("projects", "idx_projects_user_updated", "user_id, updated_at"),
    ("geographic_areas", "idx_areas_project_created", "project_id, created_at"),
    ("analysis_results", "idx_analysis_area_created", "area_id, created_at"),
    ("buildings", "idx_buildings_area_analysis", "area_id, analysis_id"),
]


def upgrade() -> None:
    conn = op.get_bind()
    for table_name, idx_name, cols in _INDEXES:
        exists = conn.execute(
            sa.text(
                "SELECT COUNT(*) FROM INFORMATION_SCHEMA.STATISTICS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :t AND INDEX_NAME = :i"
            ),
            {"t": table_name, "i": idx_name},
        ).scalar_one()
        if not exists:
            op.execute(sa.text(f"CREATE INDEX {idx_name} ON {table_name} ({cols});"))


def downgrade() -> None:
    for table_name, idx_name, _cols in reversed(_INDEXES):
        op.execute(sa.text(f"DROP INDEX {idx_name} ON {table_name};"))
