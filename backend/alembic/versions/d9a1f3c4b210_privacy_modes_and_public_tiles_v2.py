"""privacy_modes_and_public_tiles_v2

Revision ID: d9a1f3c4b210
Revises: b3c4d5e6f701
Create Date: 2026-04-23 09:20:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d9a1f3c4b210"
down_revision: Union[str, Sequence[str], None] = "b3c4d5e6f701"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "user_gps_consent",
        sa.Column("private_tracking_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "user_gps_consent",
        sa.Column("public_contribution_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )

    op.execute(
        """
        UPDATE user_gps_consent
        SET private_tracking_enabled = enabled
        """
    )

    op.alter_column("user_gps_consent", "private_tracking_enabled", server_default=None)
    op.alter_column("user_gps_consent", "public_contribution_enabled", server_default=None)

    op.create_table(
        "consent_events_v1",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("private_tracking_enabled", sa.Boolean(), nullable=False),
        sa.Column("public_contribution_enabled", sa.Boolean(), nullable=False),
        sa.Column("consent_version", sa.String(length=50), nullable=False),
        sa.Column("source", sa.String(length=50), nullable=False),
        sa.Column("request_id", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_consent_events_v1_user_id", "consent_events_v1", ["user_id"], unique=False)
    op.create_index("ix_consent_events_v1_created_at", "consent_events_v1", ["created_at"], unique=False)

    op.create_table(
        "public_mobility_tiles_v2",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tile_key", sa.String(length=64), nullable=False),
        sa.Column("segment_key", sa.String(length=255), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_minutes", sa.Integer(), nullable=False),
        sa.Column("mode", sa.String(length=20), nullable=False),
        sa.Column("point_count", sa.Integer(), nullable=False),
        sa.Column("speed_sum", sa.Float(), nullable=False),
        sa.Column("speed_samples", sa.Integer(), nullable=False),
        sa.Column("center_lat", sa.Float(), nullable=True),
        sa.Column("center_lng", sa.Float(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tile_key",
            "segment_key",
            "window_start",
            "window_minutes",
            "mode",
            name="uq_public_mobility_tiles_v2_key_window_mode",
        ),
    )
    op.create_index("ix_public_mobility_tiles_v2_tile_key", "public_mobility_tiles_v2", ["tile_key"], unique=False)
    op.create_index(
        "ix_public_mobility_tiles_v2_segment_key",
        "public_mobility_tiles_v2",
        ["segment_key"],
        unique=False,
    )
    op.create_index(
        "ix_public_mobility_tiles_v2_window_start",
        "public_mobility_tiles_v2",
        ["window_start"],
        unique=False,
    )
    op.create_index("ix_public_mobility_tiles_v2_mode", "public_mobility_tiles_v2", ["mode"], unique=False)
    op.create_index(
        "ix_public_mobility_tiles_v2_updated_at",
        "public_mobility_tiles_v2",
        ["updated_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_public_mobility_tiles_v2_updated_at", table_name="public_mobility_tiles_v2")
    op.drop_index("ix_public_mobility_tiles_v2_mode", table_name="public_mobility_tiles_v2")
    op.drop_index("ix_public_mobility_tiles_v2_window_start", table_name="public_mobility_tiles_v2")
    op.drop_index("ix_public_mobility_tiles_v2_segment_key", table_name="public_mobility_tiles_v2")
    op.drop_index("ix_public_mobility_tiles_v2_tile_key", table_name="public_mobility_tiles_v2")
    op.drop_table("public_mobility_tiles_v2")

    op.drop_index("ix_consent_events_v1_created_at", table_name="consent_events_v1")
    op.drop_index("ix_consent_events_v1_user_id", table_name="consent_events_v1")
    op.drop_table("consent_events_v1")

    op.drop_column("user_gps_consent", "public_contribution_enabled")
    op.drop_column("user_gps_consent", "private_tracking_enabled")
