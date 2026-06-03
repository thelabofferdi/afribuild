"""osm_features

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-05-15 05:30:00.000000

"""

from typing import Sequence, Union

from alembic import op
import geoalchemy2
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, Sequence[str], None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.create_table(
        "osm_features",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("osm_id", sa.BigInteger(), nullable=False),
        sa.Column("osm_type", sa.String(length=20), nullable=False),
        sa.Column("layer", sa.String(length=50), nullable=False),
        sa.Column("name", sa.String(length=500), nullable=True),
        sa.Column("tags", postgresql.JSONB(), nullable=False),
        sa.Column(
            "geom",
            geoalchemy2.types.Geometry("GEOMETRY", srid=4326, spatial_index=False),
            nullable=False,
        ),
        sa.Column("source_attribution", sa.String(length=255), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("osm_id", name="uq_osm_features_osm_id"),
    )
    op.create_index("ix_osm_features_osm_id", "osm_features", ["osm_id"], unique=False)
    op.create_index("ix_osm_features_layer", "osm_features", ["layer"], unique=False)
    op.create_index("idx_osm_features_geom", "osm_features", ["geom"], postgresql_using="gist")


def downgrade() -> None:
    op.drop_index("idx_osm_features_geom", table_name="osm_features")
    op.drop_index("ix_osm_features_layer", table_name="osm_features")
    op.drop_index("ix_osm_features_osm_id", table_name="osm_features")
    op.drop_table("osm_features")
