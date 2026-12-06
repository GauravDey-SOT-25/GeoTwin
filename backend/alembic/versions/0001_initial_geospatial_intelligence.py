"""Initial geospatial_intelligence MySQL 8.0+ InnoDB spatial schema

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-06
"""
from pathlib import Path
from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    root_sql = Path(__file__).resolve().parents[3] / "database" / "01_create_schema.sql"
    local_sql = Path(__file__).resolve().parents[1] / "schema_01_initial.sql"
    sql_path = root_sql if root_sql.exists() else local_sql
    raw_sql = sql_path.read_text(encoding="utf-8")
    conn = op.get_bind()
    for stmt in [s.strip() for s in raw_sql.split(";") if s.strip()]:
        if stmt.upper().startswith("CREATE DATABASE") or stmt.upper().startswith("USE "):
            continue
        conn.execute(sa.text(stmt))


def downgrade() -> None:
    for table in [
        "buildings",
        "analysis_results",
        "reconstruction_3d",
        "model_registry",
        "imagery_assets",
        "geographic_areas",
        "projects",
        "users",
    ]:
        op.execute(sa.text(f"DROP TABLE IF EXISTS `{table}`;"))
