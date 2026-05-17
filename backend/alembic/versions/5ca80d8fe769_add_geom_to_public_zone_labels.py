"""add geom to public_zone_labels_v1

Revision ID: 5ca80d8fe769
Revises: a7c2e9f11d42
Create Date: 2026-04-24

"""
from typing import Sequence, Union

import geoalchemy2
import sqlalchemy as sa
from alembic import op

revision: str = "5ca80d8fe769"
down_revision: Union[str, None] = "a7c2e9f11d42"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.add_column(
        "public_zone_labels_v1",
        sa.Column(
            "geom",
            geoalchemy2.types.Geometry("POINT", srid=4326),
            nullable=True,
        ),
    )
    op.execute(
        "UPDATE public_zone_labels_v1 "
        "SET geom = ST_SetSRID(ST_MakePoint(lng, lat), 4326) "
        "WHERE geom IS NULL"
    )
    op.create_index(
        "idx_public_zone_labels_v1_geom",
        "public_zone_labels_v1",
        ["geom"],
        postgresql_using="gist",
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index("idx_public_zone_labels_v1_geom", table_name="public_zone_labels_v1")
    op.drop_column("public_zone_labels_v1", "geom")
