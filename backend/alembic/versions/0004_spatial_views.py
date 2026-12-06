"""Phase 6: create MySQL 8.0+ spatial views via Alembic without duplicate init scripts

Revision ID: 0004_spatial_views
Revises: 0003_phase3_perf_indexes
Create Date: 2026-12-06
"""
from alembic import op
import sqlalchemy as sa

revision = "0004_spatial_views"
down_revision = "0003_phase3_perf_indexes"
branch_labels = None
depends_on = None


def _view_exists(conn, view_name: str) -> bool:
    cnt = conn.execute(
        sa.text(
            "SELECT COUNT(*) FROM INFORMATION_SCHEMA.VIEWS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :v"
        ),
        {"v": view_name},
    ).scalar_one()
    return int(cnt) > 0


def upgrade() -> None:
    conn = op.get_bind()
    if not _view_exists(conn, "v_geographic_area_overview"):
        op.execute(
            sa.text(
                """
                CREATE VIEW v_geographic_area_overview AS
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
                """
            )
        )
    if not _view_exists(conn, "v_building_digital_twin_inventory"):
        op.execute(
            sa.text(
                """
                CREATE VIEW v_building_digital_twin_inventory AS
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
                """
            )
        )


def downgrade() -> None:
    op.execute(sa.text("DROP VIEW IF EXISTS v_building_digital_twin_inventory;"))
    op.execute(sa.text("DROP VIEW IF EXISTS v_geographic_area_overview;"))
