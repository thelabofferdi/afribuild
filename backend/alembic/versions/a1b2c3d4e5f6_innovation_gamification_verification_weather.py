"""innovation: gamification, community verification, weather routing

Revision ID: a1b2c3d4e5f6
Revises: 5ca80d8fe769
Create Date: 2026-04-26 06:00:00.000000+00:00
"""
from alembic import op
import sqlalchemy as sa

revision = "a1b2c3d4e5f6"
down_revision = "5ca80d8fe769"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── Gamification ──────────────────────────────────────────────────────
    op.create_table(
        "user_xp_profiles",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("total_xp", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("level", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("level_name", sa.String(50), nullable=False, server_default="Explorateur"),
        sa.Column("contributions_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("verifications_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("current_streak_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("longest_streak_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_activity_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_table(
        "xp_transactions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(100), nullable=False),
        sa.Column("resource_type", sa.String(100), nullable=True),
        sa.Column("resource_id", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_xp_transactions_user_id", "xp_transactions", ["user_id"])
    op.create_index("ix_xp_transactions_reason", "xp_transactions", ["reason"])
    op.create_index("ix_xp_transactions_created_at", "xp_transactions", ["created_at"])

    op.create_table(
        "badge_definitions",
        sa.Column("id", sa.String(100), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("icon", sa.String(100), nullable=False, server_default="star"),
        sa.Column("category", sa.String(50), nullable=False),
        sa.Column("xp_reward", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("criteria", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_badge_definitions_category", "badge_definitions", ["category"])

    op.create_table(
        "user_badges",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("badge_id", sa.String(100), sa.ForeignKey("badge_definitions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("earned_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "badge_id", name="uq_user_badges_user_badge"),
    )
    op.create_index("ix_user_badges_user_id", "user_badges", ["user_id"])
    op.create_index("ix_user_badges_badge_id", "user_badges", ["badge_id"])

    op.create_table(
        "community_missions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("mission_type", sa.String(50), nullable=False),
        sa.Column("target_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("xp_reward", sa.Integer(), nullable=False, server_default="50"),
        sa.Column("category_filter", sa.String(100), nullable=True),
        sa.Column("zone_lat", sa.Float(), nullable=True),
        sa.Column("zone_lng", sa.Float(), nullable=True),
        sa.Column("zone_radius_m", sa.Float(), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_community_missions_mission_type", "community_missions", ["mission_type"])

    op.create_table(
        "user_mission_progress",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("mission_id", sa.Uuid(), sa.ForeignKey("community_missions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("progress_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "mission_id", name="uq_user_mission_progress_user_mission"),
    )
    op.create_index("ix_user_mission_progress_user_id", "user_mission_progress", ["user_id"])
    op.create_index("ix_user_mission_progress_mission_id", "user_mission_progress", ["mission_id"])

    # Seed default badges
    op.execute("""
        INSERT INTO badge_definitions (id, name, description, icon, category, xp_reward, criteria) VALUES
        ('first_contribution', 'Premier Signalement', 'Votre premiere contribution a la communaute', 'flag', 'contribution', 50, '{"contributions_count": 1}'),
        ('ten_contributions', 'Contributeur Regulier', '10 contributions publiees', 'trophy', 'contribution', 150, '{"contributions_count": 10}'),
        ('fifty_contributions', 'Cartographe Expert', '50 contributions publiees', 'map', 'contribution', 500, '{"contributions_count": 50}'),
        ('first_verification', 'Premier Verificateur', 'Premiere verification communautaire', 'check-circle', 'verification', 30, '{"verifications_count": 1}'),
        ('twenty_verifications', 'Verificateur Fiable', '20 verifications effectuees', 'shield', 'verification', 200, '{"verifications_count": 20}'),
        ('streak_7', 'Semaine Active', '7 jours consecutifs d''activite', 'fire', 'streak', 100, '{"streak_days": 7}'),
        ('streak_30', 'Mois Engage', '30 jours consecutifs d''activite', 'zap', 'streak', 500, '{"streak_days": 30}'),
        ('night_owl', 'Nocturne', 'Signalement entre 22h et 5h', 'moon', 'special', 75, '{"time_range": "22-05"}'),
        ('ambassador', 'Ambassadeur', 'Niveau 5 atteint — Ambassadeur de la communaute', 'award', 'level', 1000, '{"level": 5}')
    """)

    # ── Community Verification ────────────────────────────────────────────
    op.create_table(
        "community_votes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("contribution_id", sa.Uuid(), sa.ForeignKey("contributions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("voter_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("vote", sa.String(20), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("voter_trust_score", sa.Float(), nullable=False, server_default="0.5"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("contribution_id", "voter_id", name="uq_community_votes_contribution_voter"),
    )
    op.create_index("ix_community_votes_contribution_id", "community_votes", ["contribution_id"])
    op.create_index("ix_community_votes_voter_id", "community_votes", ["voter_id"])
    op.create_index("ix_community_votes_created_at", "community_votes", ["created_at"])

    op.create_table(
        "verification_summaries",
        sa.Column("contribution_id", sa.Uuid(), sa.ForeignKey("contributions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("confirm_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("deny_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("weighted_score", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("auto_published", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("auto_published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    # ── Weather cache for routing ─────────────────────────────────────────
    op.create_table(
        "weather_route_cache",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("cache_key", sa.String(128), nullable=False, unique=True),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lng", sa.Float(), nullable=False),
        sa.Column("weather_main", sa.String(50), nullable=False),
        sa.Column("weather_description", sa.String(200), nullable=True),
        sa.Column("temp_celsius", sa.Float(), nullable=True),
        sa.Column("humidity_percent", sa.Float(), nullable=True),
        sa.Column("wind_speed_ms", sa.Float(), nullable=True),
        sa.Column("rain_1h_mm", sa.Float(), nullable=True, server_default="0.0"),
        sa.Column("visibility_m", sa.Float(), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_weather_route_cache_cache_key", "weather_route_cache", ["cache_key"])


def downgrade() -> None:
    op.drop_table("weather_route_cache")
    op.drop_table("verification_summaries")
    op.drop_table("community_votes")
    op.drop_table("user_mission_progress")
    op.drop_table("community_missions")
    op.drop_table("user_badges")
    op.drop_table("badge_definitions")
    op.drop_table("xp_transactions")
    op.drop_table("user_xp_profiles")
