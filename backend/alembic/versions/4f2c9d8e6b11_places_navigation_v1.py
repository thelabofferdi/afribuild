"""places_navigation_v1

Revision ID: 4f2c9d8e6b11
Revises: c1d7e8f4a2b0
Create Date: 2026-04-20 23:59:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "4f2c9d8e6b11"
down_revision: Union[str, Sequence[str], None] = "c1d7e8f4a2b0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "place_search_history_v1",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("query", sa.String(length=255), nullable=False),
        sa.Column("normalized_query", sa.String(length=255), nullable=False),
        sa.Column("place_type", sa.String(length=80), nullable=True),
        sa.Column("result_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_place_search_history_v1_user_id", "place_search_history_v1", ["user_id"], unique=False)
    op.create_index("ix_place_search_history_v1_normalized_query", "place_search_history_v1", ["normalized_query"], unique=False)
    op.create_index("ix_place_search_history_v1_created_at", "place_search_history_v1", ["created_at"], unique=False)

    op.create_table(
        "saved_places_v1",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column("place_id", sa.String(length=120), nullable=False),
        sa.Column("place_name", sa.String(length=500), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lng", sa.Float(), nullable=False),
        sa.Column("address", sa.String(length=500), nullable=True),
        sa.Column("place_type", sa.String(length=80), nullable=True),
        sa.Column("is_home", sa.Boolean(), nullable=False),
        sa.Column("is_work", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "place_id", name="uq_saved_places_v1_user_place_id"),
    )
    op.create_index("ix_saved_places_v1_user_id", "saved_places_v1", ["user_id"], unique=False)
    op.create_index("ix_saved_places_v1_place_id", "saved_places_v1", ["place_id"], unique=False)

    op.create_table(
        "navigation_sessions_v1",
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("trip_id", sa.Uuid(), nullable=True),
        sa.Column("origin", sa.JSON(), nullable=False),
        sa.Column("destination", sa.JSON(), nullable=False),
        sa.Column("route_provider", sa.String(length=50), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("current_index", sa.Integer(), nullable=False),
        sa.Column("last_lat", sa.Float(), nullable=True),
        sa.Column("last_lng", sa.Float(), nullable=True),
        sa.Column("last_eta_sec", sa.Float(), nullable=True),
        sa.Column("reroute_count", sa.Integer(), nullable=False),
        sa.Column("route_mode", sa.String(length=20), nullable=False),
        sa.Column("route_geometry", sa.JSON(), nullable=True),
        sa.Column("route_distance_m", sa.Float(), nullable=True),
        sa.Column("route_duration_s", sa.Float(), nullable=True),
        sa.Column("share_token", sa.String(length=128), nullable=True),
        sa.Column("share_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("arrival_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["trip_id"], ["trip_sessions_v1.trip_id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("session_id"),
        sa.UniqueConstraint("share_token", name="uq_navigation_sessions_v1_share_token"),
    )
    op.create_index("ix_navigation_sessions_v1_user_id", "navigation_sessions_v1", ["user_id"], unique=False)
    op.create_index("ix_navigation_sessions_v1_trip_id", "navigation_sessions_v1", ["trip_id"], unique=False)
    op.create_index("ix_navigation_sessions_v1_status", "navigation_sessions_v1", ["status"], unique=False)
    op.create_index("ix_navigation_sessions_v1_started_at", "navigation_sessions_v1", ["started_at"], unique=False)
    op.create_index("ix_navigation_sessions_v1_updated_at", "navigation_sessions_v1", ["updated_at"], unique=False)
    op.create_index("ix_navigation_sessions_v1_ended_at", "navigation_sessions_v1", ["ended_at"], unique=False)
    op.create_index("ix_navigation_sessions_v1_share_token", "navigation_sessions_v1", ["share_token"], unique=False)

    op.create_table(
        "navigation_events_v1",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(length=80), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["navigation_sessions_v1.session_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_navigation_events_v1_session_id", "navigation_events_v1", ["session_id"], unique=False)
    op.create_index("ix_navigation_events_v1_event_type", "navigation_events_v1", ["event_type"], unique=False)
    op.create_index("ix_navigation_events_v1_created_at", "navigation_events_v1", ["created_at"], unique=False)

    op.create_table(
        "places_cache_v1",
        sa.Column("cache_key", sa.String(length=255), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("cache_key"),
    )
    op.create_index("ix_places_cache_v1_expires_at", "places_cache_v1", ["expires_at"], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_places_cache_v1_expires_at", table_name="places_cache_v1")
    op.drop_table("places_cache_v1")

    op.drop_index("ix_navigation_events_v1_created_at", table_name="navigation_events_v1")
    op.drop_index("ix_navigation_events_v1_event_type", table_name="navigation_events_v1")
    op.drop_index("ix_navigation_events_v1_session_id", table_name="navigation_events_v1")
    op.drop_table("navigation_events_v1")

    op.drop_index("ix_navigation_sessions_v1_share_token", table_name="navigation_sessions_v1")
    op.drop_index("ix_navigation_sessions_v1_ended_at", table_name="navigation_sessions_v1")
    op.drop_index("ix_navigation_sessions_v1_updated_at", table_name="navigation_sessions_v1")
    op.drop_index("ix_navigation_sessions_v1_started_at", table_name="navigation_sessions_v1")
    op.drop_index("ix_navigation_sessions_v1_status", table_name="navigation_sessions_v1")
    op.drop_index("ix_navigation_sessions_v1_trip_id", table_name="navigation_sessions_v1")
    op.drop_index("ix_navigation_sessions_v1_user_id", table_name="navigation_sessions_v1")
    op.drop_table("navigation_sessions_v1")

    op.drop_index("ix_saved_places_v1_place_id", table_name="saved_places_v1")
    op.drop_index("ix_saved_places_v1_user_id", table_name="saved_places_v1")
    op.drop_table("saved_places_v1")

    op.drop_index("ix_place_search_history_v1_created_at", table_name="place_search_history_v1")
    op.drop_index("ix_place_search_history_v1_normalized_query", table_name="place_search_history_v1")
    op.drop_index("ix_place_search_history_v1_user_id", table_name="place_search_history_v1")
    op.drop_table("place_search_history_v1")
