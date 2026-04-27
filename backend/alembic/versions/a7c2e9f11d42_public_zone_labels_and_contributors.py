"""public_zone_labels_and_contributors

Revision ID: a7c2e9f11d42
Revises: f6b2d9a9c314
Create Date: 2026-04-23 12:58:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a7c2e9f11d42"
down_revision: Union[str, Sequence[str], None] = "f6b2d9a9c314"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "public_mobility_tiles_v2",
        sa.Column("contributor_count", sa.Integer(), nullable=False, server_default=sa.text("1")),
    )
    op.execute(
        """
        UPDATE public_mobility_tiles_v2
        SET contributor_count = GREATEST(1, point_count)
        """
    )
    op.alter_column("public_mobility_tiles_v2", "contributor_count", server_default=None)

    op.create_table(
        "public_zone_labels_v1",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("slug", sa.String(length=140), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lng", sa.Float(), nullable=False),
        sa.Column("radius_m", sa.Integer(), nullable=False),
        sa.Column("category", sa.String(length=50), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("source_note", sa.String(length=120), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejection_reason", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_public_zone_labels_v1_created_by_user_id",
        "public_zone_labels_v1",
        ["created_by_user_id"],
        unique=False,
    )
    op.create_index(
        "ix_public_zone_labels_v1_status",
        "public_zone_labels_v1",
        ["status"],
        unique=False,
    )
    op.create_index(
        "ix_public_zone_labels_v1_slug",
        "public_zone_labels_v1",
        ["slug"],
        unique=False,
    )
    op.create_index(
        "ix_public_zone_labels_v1_published_at",
        "public_zone_labels_v1",
        ["published_at"],
        unique=False,
    )
    op.create_index(
        "ix_public_zone_labels_v1_created_at",
        "public_zone_labels_v1",
        ["created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_public_zone_labels_v1_created_at", table_name="public_zone_labels_v1")
    op.drop_index("ix_public_zone_labels_v1_published_at", table_name="public_zone_labels_v1")
    op.drop_index("ix_public_zone_labels_v1_slug", table_name="public_zone_labels_v1")
    op.drop_index("ix_public_zone_labels_v1_status", table_name="public_zone_labels_v1")
    op.drop_index("ix_public_zone_labels_v1_created_by_user_id", table_name="public_zone_labels_v1")
    op.drop_table("public_zone_labels_v1")

    op.drop_column("public_mobility_tiles_v2", "contributor_count")
