"""privacy_and_telemetry_v1

Revision ID: 9a6b3d4127f1
Revises: 8c9f4fdbde3a
Create Date: 2026-04-19 16:40:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "9a6b3d4127f1"
down_revision: Union[str, Sequence[str], None] = "8c9f4fdbde3a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "user_gps_consent",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("consent_version", sa.String(length=50), nullable=False),
        sa.Column("source", sa.String(length=50), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_enabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_disabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )

    op.create_table(
        "gps_telemetry_raw_v1",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("pseudo_device_id", sa.String(length=96), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lng", sa.Float(), nullable=False),
        sa.Column("speed_kph", sa.Float(), nullable=True),
        sa.Column("heading", sa.Float(), nullable=True),
        sa.Column("accuracy_m", sa.Float(), nullable=True),
        sa.Column("mode", sa.String(length=20), nullable=False),
        sa.Column("trip_hint", sa.String(length=120), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "pseudo_device_id",
            "recorded_at",
            "lat",
            "lng",
            "mode",
            name="uq_gps_telemetry_raw_v1_pseudo_recorded_loc_mode",
        ),
    )
    op.create_index("ix_gps_telemetry_raw_v1_user_id", "gps_telemetry_raw_v1", ["user_id"], unique=False)
    op.create_index(
        "ix_gps_telemetry_raw_v1_pseudo_device_id",
        "gps_telemetry_raw_v1",
        ["pseudo_device_id"],
        unique=False,
    )
    op.create_index(
        "ix_gps_telemetry_raw_v1_idempotency_key",
        "gps_telemetry_raw_v1",
        ["idempotency_key"],
        unique=False,
    )
    op.create_index(
        "ix_gps_telemetry_raw_v1_recorded_at",
        "gps_telemetry_raw_v1",
        ["recorded_at"],
        unique=False,
    )
    op.create_index(
        "ix_gps_telemetry_raw_v1_ingested_at",
        "gps_telemetry_raw_v1",
        ["ingested_at"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_gps_telemetry_raw_v1_ingested_at", table_name="gps_telemetry_raw_v1")
    op.drop_index("ix_gps_telemetry_raw_v1_recorded_at", table_name="gps_telemetry_raw_v1")
    op.drop_index("ix_gps_telemetry_raw_v1_idempotency_key", table_name="gps_telemetry_raw_v1")
    op.drop_index("ix_gps_telemetry_raw_v1_pseudo_device_id", table_name="gps_telemetry_raw_v1")
    op.drop_index("ix_gps_telemetry_raw_v1_user_id", table_name="gps_telemetry_raw_v1")
    op.drop_table("gps_telemetry_raw_v1")

    op.drop_table("user_gps_consent")
