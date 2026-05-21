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
    # Skip PostGIS for now - add geom as regular column
    # TODO: Enable PostGIS when database supports it
    op.add_column(
        "public_zone_labels_v1",
        sa.Column("geom", sa.String, nullable=True),
    )


def downgrade() -> None:
    op.drop_index("idx_public_zone_labels_v1_geom", table_name="public_zone_labels_v1")
    op.drop_column("public_zone_labels_v1", "geom")
