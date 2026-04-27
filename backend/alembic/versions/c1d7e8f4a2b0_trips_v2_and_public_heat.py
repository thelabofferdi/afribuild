"""trips_v2_and_public_heat

Revision ID: c1d7e8f4a2b0
Revises: 9a6b3d4127f1
Create Date: 2026-04-19 17:25:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c1d7e8f4a2b0"
down_revision: Union[str, Sequence[str], None] = "9a6b3d4127f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "gps_telemetry_matched_v1",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("raw_id", sa.Uuid(), nullable=False),
        sa.Column("segment_key", sa.String(length=255), nullable=False),
        sa.Column("tile_key", sa.String(length=64), nullable=False),
        sa.Column("snapped_lat", sa.Float(), nullable=False),
        sa.Column("snapped_lng", sa.Float(), nullable=False),
        sa.Column("match_confidence", sa.Float(), nullable=False),
        sa.Column("matched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["raw_id"], ["gps_telemetry_raw_v1.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("raw_id"),
    )
    op.create_index("ix_gps_telemetry_matched_v1_raw_id", "gps_telemetry_matched_v1", ["raw_id"], unique=False)
    op.create_index(
        "ix_gps_telemetry_matched_v1_segment_key",
        "gps_telemetry_matched_v1",
        ["segment_key"],
        unique=False,
    )
    op.create_index("ix_gps_telemetry_matched_v1_tile_key", "gps_telemetry_matched_v1", ["tile_key"], unique=False)
    op.create_index(
        "ix_gps_telemetry_matched_v1_matched_at",
        "gps_telemetry_matched_v1",
        ["matched_at"],
        unique=False,
    )

    op.create_table(
        "trip_sessions_v1",
        sa.Column("trip_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("pseudo_device_id", sa.String(length=96), nullable=False),
        sa.Column("mode", sa.String(length=20), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_s", sa.Float(), nullable=False),
        sa.Column("distance_m", sa.Float(), nullable=False),
        sa.Column("stops_count", sa.Integer(), nullable=False),
        sa.Column("point_count", sa.Integer(), nullable=False),
        sa.Column("origin_lat", sa.Float(), nullable=True),
        sa.Column("origin_lng", sa.Float(), nullable=True),
        sa.Column("destination_lat", sa.Float(), nullable=True),
        sa.Column("destination_lng", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("trip_id"),
    )
    op.create_index("ix_trip_sessions_v1_user_id", "trip_sessions_v1", ["user_id"], unique=False)
    op.create_index(
        "ix_trip_sessions_v1_pseudo_device_id",
        "trip_sessions_v1",
        ["pseudo_device_id"],
        unique=False,
    )
    op.create_index("ix_trip_sessions_v1_start_at", "trip_sessions_v1", ["start_at"], unique=False)
    op.create_index("ix_trip_sessions_v1_end_at", "trip_sessions_v1", ["end_at"], unique=False)
    op.create_index(
        "ix_trip_sessions_v1_user_start_desc",
        "trip_sessions_v1",
        ["user_id", "start_at"],
        unique=False,
    )

    op.create_table(
        "trip_points_v1",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("trip_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("raw_lat", sa.Float(), nullable=False),
        sa.Column("raw_lng", sa.Float(), nullable=False),
        sa.Column("snapped_lat", sa.Float(), nullable=False),
        sa.Column("snapped_lng", sa.Float(), nullable=False),
        sa.Column("speed_kph", sa.Float(), nullable=True),
        sa.Column("accuracy_m", sa.Float(), nullable=True),
        sa.Column("match_confidence", sa.Float(), nullable=True),
        sa.Column("segment_key", sa.String(length=255), nullable=False),
        sa.Column("tile_key", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["trip_id"], ["trip_sessions_v1.trip_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trip_id", "seq", name="uq_trip_points_v1_trip_seq"),
    )
    op.create_index("ix_trip_points_v1_trip_id", "trip_points_v1", ["trip_id"], unique=False)
    op.create_index("ix_trip_points_v1_recorded_at", "trip_points_v1", ["recorded_at"], unique=False)

    op.create_table(
        "geo_context_cache_v1",
        sa.Column("tile_key", sa.String(length=64), nullable=False),
        sa.Column("quartier", sa.String(length=120), nullable=True),
        sa.Column("arrondissement", sa.String(length=120), nullable=True),
        sa.Column("commune", sa.String(length=120), nullable=True),
        sa.Column("road_class", sa.String(length=50), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("tile_key"),
    )

    op.create_table(
        "traffic_training_dataset_v2",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("segment_key", sa.String(length=255), nullable=False),
        sa.Column("tile_key", sa.String(length=64), nullable=False),
        sa.Column("bucket_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("mode", sa.String(length=20), nullable=False),
        sa.Column("travel_time_sec", sa.Float(), nullable=False),
        sa.Column("distance_m", sa.Float(), nullable=False),
        sa.Column("avg_speed_kph", sa.Float(), nullable=False),
        sa.Column("p50_speed_kph", sa.Float(), nullable=False),
        sa.Column("p95_speed_kph", sa.Float(), nullable=False),
        sa.Column("stops_count", sa.Integer(), nullable=False),
        sa.Column("stop_ratio", sa.Float(), nullable=False),
        sa.Column("incident_count_nearby", sa.Integer(), nullable=False),
        sa.Column("precipitation_mm", sa.Float(), nullable=True),
        sa.Column("gps_accuracy_m", sa.Float(), nullable=True),
        sa.Column("match_confidence", sa.Float(), nullable=True),
        sa.Column("hour_of_day", sa.Integer(), nullable=False),
        sa.Column("day_of_week", sa.Integer(), nullable=False),
        sa.Column("is_weekend", sa.Boolean(), nullable=False),
        sa.Column("is_peak", sa.Boolean(), nullable=False),
        sa.Column("road_class", sa.String(length=50), nullable=True),
        sa.Column("quartier", sa.String(length=120), nullable=True),
        sa.Column("arrondissement", sa.String(length=120), nullable=True),
        sa.Column("density_bucket", sa.String(length=20), nullable=False),
        sa.Column("feature_version", sa.String(length=20), nullable=False),
        sa.Column("label_source", sa.String(length=50), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "segment_key",
            "bucket_start",
            "mode",
            "feature_version",
            "label_source",
            name="uq_traffic_training_dataset_v2_key_bucket_mode_feature_label",
        ),
    )
    op.create_index(
        "ix_traffic_training_dataset_v2_segment_key",
        "traffic_training_dataset_v2",
        ["segment_key"],
        unique=False,
    )
    op.create_index(
        "ix_traffic_training_dataset_v2_bucket_start",
        "traffic_training_dataset_v2",
        ["bucket_start"],
        unique=False,
    )
    op.create_index(
        "ix_traffic_training_dataset_v2_tile_key",
        "traffic_training_dataset_v2",
        ["tile_key"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_traffic_training_dataset_v2_tile_key", table_name="traffic_training_dataset_v2")
    op.drop_index("ix_traffic_training_dataset_v2_bucket_start", table_name="traffic_training_dataset_v2")
    op.drop_index("ix_traffic_training_dataset_v2_segment_key", table_name="traffic_training_dataset_v2")
    op.drop_table("traffic_training_dataset_v2")

    op.drop_table("geo_context_cache_v1")

    op.drop_index("ix_trip_points_v1_recorded_at", table_name="trip_points_v1")
    op.drop_index("ix_trip_points_v1_trip_id", table_name="trip_points_v1")
    op.drop_table("trip_points_v1")

    op.drop_index("ix_trip_sessions_v1_user_start_desc", table_name="trip_sessions_v1")
    op.drop_index("ix_trip_sessions_v1_end_at", table_name="trip_sessions_v1")
    op.drop_index("ix_trip_sessions_v1_start_at", table_name="trip_sessions_v1")
    op.drop_index("ix_trip_sessions_v1_pseudo_device_id", table_name="trip_sessions_v1")
    op.drop_index("ix_trip_sessions_v1_user_id", table_name="trip_sessions_v1")
    op.drop_table("trip_sessions_v1")

    op.drop_index("ix_gps_telemetry_matched_v1_matched_at", table_name="gps_telemetry_matched_v1")
    op.drop_index("ix_gps_telemetry_matched_v1_tile_key", table_name="gps_telemetry_matched_v1")
    op.drop_index("ix_gps_telemetry_matched_v1_segment_key", table_name="gps_telemetry_matched_v1")
    op.drop_index("ix_gps_telemetry_matched_v1_raw_id", table_name="gps_telemetry_matched_v1")
    op.drop_table("gps_telemetry_matched_v1")
