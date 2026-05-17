"""spatial_context_engine_v1

Revision ID: d4e5f6a7b8c9
Revises: f1a2b3c4d5e6
Create Date: 2026-04-26 18:45:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, Sequence[str], None] = "f1a2b3c4d5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "route_contexts_v1",
        sa.Column("context_id", sa.Uuid(), nullable=False),
        sa.Column("route_hash", sa.String(length=128), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=True),
        sa.Column("mode", sa.String(length=20), nullable=False),
        sa.Column("origin", sa.JSON(), nullable=False),
        sa.Column("destination", sa.JSON(), nullable=False),
        sa.Column("geometry", sa.JSON(), nullable=False),
        sa.Column("corridor_radius_m", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=40), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("context_id"),
    )
    op.create_index("ix_route_contexts_v1_route_hash", "route_contexts_v1", ["route_hash"], unique=False)
    op.create_index("ix_route_contexts_v1_session_id", "route_contexts_v1", ["session_id"], unique=False)
    op.create_index("ix_route_contexts_v1_mode", "route_contexts_v1", ["mode"], unique=False)
    op.create_index("ix_route_contexts_v1_status", "route_contexts_v1", ["status"], unique=False)
    op.create_index("ix_route_contexts_v1_expires_at", "route_contexts_v1", ["expires_at"], unique=False)
    op.create_index("ix_route_contexts_v1_updated_at", "route_contexts_v1", ["updated_at"], unique=False)

    op.create_table(
        "route_context_segments_v1",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("context_id", sa.Uuid(), nullable=False),
        sa.Column("segment_index", sa.Integer(), nullable=False),
        sa.Column("geometry_index_start", sa.Integer(), nullable=False),
        sa.Column("geometry_index_end", sa.Integer(), nullable=False),
        sa.Column("maneuver_type", sa.String(length=40), nullable=True),
        sa.Column("distance_m", sa.Float(), nullable=False),
        sa.Column("duration_s", sa.Float(), nullable=False),
        sa.Column("anchor_lat", sa.Float(), nullable=False),
        sa.Column("anchor_lng", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(["context_id"], ["route_contexts_v1.context_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_route_context_segments_v1_context_id", "route_context_segments_v1", ["context_id"], unique=False)
    op.create_index(
        "ix_route_context_segments_v1_context_segment",
        "route_context_segments_v1",
        ["context_id", "segment_index"],
        unique=False,
    )

    op.create_table(
        "route_context_features_v1",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("context_id", sa.Uuid(), nullable=False),
        sa.Column("segment_index", sa.Integer(), nullable=False),
        sa.Column("feature_ref", sa.String(length=120), nullable=False),
        sa.Column("feature_name", sa.String(length=500), nullable=False),
        sa.Column("feature_category", sa.String(length=80), nullable=False),
        sa.Column("side", sa.String(length=20), nullable=True),
        sa.Column("distance_to_route_m", sa.Float(), nullable=False),
        sa.Column("distance_to_anchor_m", sa.Float(), nullable=False),
        sa.Column("distance_along_route_m", sa.Float(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(["context_id"], ["route_contexts_v1.context_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_route_context_features_v1_context_id", "route_context_features_v1", ["context_id"], unique=False)
    op.create_index("ix_route_context_features_v1_feature_ref", "route_context_features_v1", ["feature_ref"], unique=False)
    op.create_index(
        "ix_route_context_features_v1_context_segment",
        "route_context_features_v1",
        ["context_id", "segment_index"],
        unique=False,
    )
    op.create_index(
        "ix_route_context_features_v1_feature_category",
        "route_context_features_v1",
        ["feature_category"],
        unique=False,
    )

    op.create_table(
        "navigation_cues_v1",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("context_id", sa.Uuid(), nullable=False),
        sa.Column("segment_index", sa.Integer(), nullable=False),
        sa.Column("cue_index", sa.Integer(), nullable=False),
        sa.Column("cue_type", sa.String(length=40), nullable=False),
        sa.Column("text", sa.String(length=500), nullable=False),
        sa.Column("speech_text", sa.String(length=500), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("trigger_distance_m", sa.Float(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["context_id"], ["route_contexts_v1.context_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_navigation_cues_v1_context_id", "navigation_cues_v1", ["context_id"], unique=False)
    op.create_index(
        "ix_navigation_cues_v1_context_cue",
        "navigation_cues_v1",
        ["context_id", "cue_index"],
        unique=False,
    )

    op.add_column("navigation_sessions_v1", sa.Column("context_id", sa.Uuid(), nullable=True))
    op.add_column("navigation_sessions_v1", sa.Column("context_version", sa.String(length=32), nullable=True))
    op.add_column("navigation_sessions_v1", sa.Column("context_status", sa.String(length=20), nullable=True))
    op.create_index("ix_navigation_sessions_v1_context_id", "navigation_sessions_v1", ["context_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_navigation_sessions_v1_context_id", table_name="navigation_sessions_v1")
    op.drop_column("navigation_sessions_v1", "context_status")
    op.drop_column("navigation_sessions_v1", "context_version")
    op.drop_column("navigation_sessions_v1", "context_id")

    op.drop_index("ix_navigation_cues_v1_context_cue", table_name="navigation_cues_v1")
    op.drop_index("ix_navigation_cues_v1_context_id", table_name="navigation_cues_v1")
    op.drop_table("navigation_cues_v1")

    op.drop_index("ix_route_context_features_v1_feature_category", table_name="route_context_features_v1")
    op.drop_index("ix_route_context_features_v1_context_segment", table_name="route_context_features_v1")
    op.drop_index("ix_route_context_features_v1_feature_ref", table_name="route_context_features_v1")
    op.drop_index("ix_route_context_features_v1_context_id", table_name="route_context_features_v1")
    op.drop_table("route_context_features_v1")

    op.drop_index("ix_route_context_segments_v1_context_segment", table_name="route_context_segments_v1")
    op.drop_index("ix_route_context_segments_v1_context_id", table_name="route_context_segments_v1")
    op.drop_table("route_context_segments_v1")

    op.drop_index("ix_route_contexts_v1_updated_at", table_name="route_contexts_v1")
    op.drop_index("ix_route_contexts_v1_expires_at", table_name="route_contexts_v1")
    op.drop_index("ix_route_contexts_v1_status", table_name="route_contexts_v1")
    op.drop_index("ix_route_contexts_v1_mode", table_name="route_contexts_v1")
    op.drop_index("ix_route_contexts_v1_session_id", table_name="route_contexts_v1")
    op.drop_index("ix_route_contexts_v1_route_hash", table_name="route_contexts_v1")
    op.drop_table("route_contexts_v1")
