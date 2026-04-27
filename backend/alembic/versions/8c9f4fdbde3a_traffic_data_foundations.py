"""traffic_data_foundations

Revision ID: 8c9f4fdbde3a
Revises: 3a4b0b58e8c1
Create Date: 2026-04-19 10:30:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "8c9f4fdbde3a"
down_revision: Union[str, Sequence[str], None] = "3a4b0b58e8c1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "gps_traces_raw",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("trace_id", sa.String(length=128), nullable=False),
        sa.Column("source", sa.String(length=50), nullable=False),
        sa.Column("device_hash", sa.String(length=128), nullable=True),
        sa.Column("mode", sa.String(length=20), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lng", sa.Float(), nullable=False),
        sa.Column("speed_kph", sa.Float(), nullable=True),
        sa.Column("heading_deg", sa.Float(), nullable=True),
        sa.Column("accuracy_m", sa.Float(), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trace_id", "recorded_at", name="uq_gps_traces_raw_trace_recorded"),
    )
    op.create_index("ix_gps_traces_raw_trace_id", "gps_traces_raw", ["trace_id"], unique=False)
    op.create_index("ix_gps_traces_raw_device_hash", "gps_traces_raw", ["device_hash"], unique=False)
    op.create_index("ix_gps_traces_raw_recorded_at", "gps_traces_raw", ["recorded_at"], unique=False)

    op.create_table(
        "gps_traces_matched",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("raw_trace_id", sa.Uuid(), nullable=False),
        sa.Column("segment_key", sa.String(length=255), nullable=False),
        sa.Column("snapped_lat", sa.Float(), nullable=False),
        sa.Column("snapped_lng", sa.Float(), nullable=False),
        sa.Column("distance_to_segment_m", sa.Float(), nullable=False),
        sa.Column("confidence_score", sa.Float(), nullable=False),
        sa.Column("matched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["raw_trace_id"], ["gps_traces_raw.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("raw_trace_id"),
    )
    op.create_index("ix_gps_traces_matched_raw_trace_id", "gps_traces_matched", ["raw_trace_id"], unique=False)
    op.create_index("ix_gps_traces_matched_segment_key", "gps_traces_matched", ["segment_key"], unique=False)
    op.create_index("ix_gps_traces_matched_matched_at", "gps_traces_matched", ["matched_at"], unique=False)

    op.create_table(
        "segment_speed_observations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("segment_key", sa.String(length=255), nullable=False),
        sa.Column("bucket_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("mode", sa.String(length=20), nullable=False),
        sa.Column("segment_lat", sa.Float(), nullable=False),
        sa.Column("segment_lng", sa.Float(), nullable=False),
        sa.Column("sample_count", sa.Integer(), nullable=False),
        sa.Column("avg_speed_kph", sa.Float(), nullable=False),
        sa.Column("p50_speed_kph", sa.Float(), nullable=False),
        sa.Column("p95_speed_kph", sa.Float(), nullable=False),
        sa.Column("source_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "segment_key",
            "bucket_start",
            "mode",
            name="uq_segment_speed_observations_key_bucket_mode",
        ),
    )
    op.create_index(
        "ix_segment_speed_observations_segment_key",
        "segment_speed_observations",
        ["segment_key"],
        unique=False,
    )
    op.create_index(
        "ix_segment_speed_observations_bucket_start",
        "segment_speed_observations",
        ["bucket_start"],
        unique=False,
    )

    op.create_table(
        "incident_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("contribution_id", sa.Uuid(), nullable=True),
        sa.Column("source", sa.String(length=50), nullable=False),
        sa.Column("category", sa.String(length=100), nullable=False),
        sa.Column("severity", sa.String(length=50), nullable=True),
        sa.Column("lat", sa.Float(), nullable=True),
        sa.Column("lng", sa.Float(), nullable=True),
        sa.Column("event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["contribution_id"], ["contributions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("contribution_id", name="uq_incident_events_contribution_id"),
    )
    op.create_index("ix_incident_events_contribution_id", "incident_events", ["contribution_id"], unique=False)
    op.create_index("ix_incident_events_category", "incident_events", ["category"], unique=False)
    op.create_index("ix_incident_events_event_at", "incident_events", ["event_at"], unique=False)

    op.create_table(
        "weather_buckets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("bucket_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("bucket_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tile_key", sa.String(length=64), nullable=False),
        sa.Column("source", sa.String(length=50), nullable=False),
        sa.Column("precipitation_mm", sa.Float(), nullable=True),
        sa.Column("temperature_c", sa.Float(), nullable=True),
        sa.Column("wind_speed_kph", sa.Float(), nullable=True),
        sa.Column("quality_flag", sa.String(length=30), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("bucket_start", "tile_key", name="uq_weather_buckets_start_tile"),
    )
    op.create_index("ix_weather_buckets_bucket_start", "weather_buckets", ["bucket_start"], unique=False)
    op.create_index("ix_weather_buckets_tile_key", "weather_buckets", ["tile_key"], unique=False)

    op.create_table(
        "traffic_training_dataset_v1",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("segment_key", sa.String(length=255), nullable=False),
        sa.Column("bucket_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("mode", sa.String(length=20), nullable=False),
        sa.Column("travel_time_sec", sa.Float(), nullable=False),
        sa.Column("distance_m", sa.Float(), nullable=False),
        sa.Column("avg_speed_kph", sa.Float(), nullable=False),
        sa.Column("historical_avg_speed_kph", sa.Float(), nullable=True),
        sa.Column("incident_count", sa.Integer(), nullable=False),
        sa.Column("precipitation_mm", sa.Float(), nullable=True),
        sa.Column("hour_of_day", sa.Integer(), nullable=False),
        sa.Column("day_of_week", sa.Integer(), nullable=False),
        sa.Column("is_weekend", sa.Boolean(), nullable=False),
        sa.Column("feature_version", sa.String(length=20), nullable=False),
        sa.Column("label_source", sa.String(length=50), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "segment_key",
            "bucket_start",
            "mode",
            "feature_version",
            name="uq_traffic_training_dataset_v1_key_bucket_mode_feature",
        ),
    )
    op.create_index(
        "ix_traffic_training_dataset_v1_segment_key",
        "traffic_training_dataset_v1",
        ["segment_key"],
        unique=False,
    )
    op.create_index(
        "ix_traffic_training_dataset_v1_bucket_start",
        "traffic_training_dataset_v1",
        ["bucket_start"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_traffic_training_dataset_v1_bucket_start", table_name="traffic_training_dataset_v1")
    op.drop_index("ix_traffic_training_dataset_v1_segment_key", table_name="traffic_training_dataset_v1")
    op.drop_table("traffic_training_dataset_v1")

    op.drop_index("ix_weather_buckets_tile_key", table_name="weather_buckets")
    op.drop_index("ix_weather_buckets_bucket_start", table_name="weather_buckets")
    op.drop_table("weather_buckets")

    op.drop_index("ix_incident_events_event_at", table_name="incident_events")
    op.drop_index("ix_incident_events_category", table_name="incident_events")
    op.drop_index("ix_incident_events_contribution_id", table_name="incident_events")
    op.drop_table("incident_events")

    op.drop_index("ix_segment_speed_observations_bucket_start", table_name="segment_speed_observations")
    op.drop_index("ix_segment_speed_observations_segment_key", table_name="segment_speed_observations")
    op.drop_table("segment_speed_observations")

    op.drop_index("ix_gps_traces_matched_matched_at", table_name="gps_traces_matched")
    op.drop_index("ix_gps_traces_matched_segment_key", table_name="gps_traces_matched")
    op.drop_index("ix_gps_traces_matched_raw_trace_id", table_name="gps_traces_matched")
    op.drop_table("gps_traces_matched")

    op.drop_index("ix_gps_traces_raw_recorded_at", table_name="gps_traces_raw")
    op.drop_index("ix_gps_traces_raw_device_hash", table_name="gps_traces_raw")
    op.drop_index("ix_gps_traces_raw_trace_id", table_name="gps_traces_raw")
    op.drop_table("gps_traces_raw")
