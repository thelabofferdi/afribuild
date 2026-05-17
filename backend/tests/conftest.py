import asyncio
from collections.abc import Generator
from pathlib import Path

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from redis.asyncio import from_url

from app.core.config import settings
from app.core.limiter import limiter
from app.db.session import engine
from app.main import app

TABLES_TO_TRUNCATE = (
    "recurring_trips",
    "favorite_routes",
    "notification_preferences",
    "user_notifications",
    "annotation_agreements",
    "map_annotations",
    "weather_route_cache",
    "verification_summaries",
    "community_votes",
    "user_mission_progress",
    "community_missions",
    "user_badges",
    "xp_transactions",
    "user_xp_profiles",
    "public_zone_labels_v1",
    "public_mobility_tiles_v2",
    "consent_events_v1",
    "place_contribution_missions_v1",
    "contribution_embeddings_v1",
    "navigation_events_v1",
    "navigation_sessions_v1",
    "navigation_cues_v1",
    "route_context_features_v1",
    "route_context_segments_v1",
    "route_contexts_v1",
    "places_cache_v1",
    "saved_places_v1",
    "place_search_history_v1",
    "traffic_training_dataset_v2",
    "geo_context_cache_v1",
    "trip_points_v1",
    "trip_sessions_v1",
    "gps_telemetry_matched_v1",
    "gps_telemetry_raw_v1",
    "user_gps_consent",
    "traffic_training_dataset_v1",
    "weather_buckets",
    "incident_events",
    "segment_speed_observations",
    "gps_traces_matched",
    "gps_traces_raw",
    "audit_logs",
    "user_restrictions",
    "alert_events",
    "alert_subscriptions",
    "feedback_events",
    "ai_enrichments",
    "moderation_decisions",
    "contributions",
    "osm_features",
    "users",
)


async def _truncate_tables() -> None:
    dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public'
              AND table_name = ANY($1::text[])
            ORDER BY table_name
            """,
            list(TABLES_TO_TRUNCATE),
        )
        existing_tables = [row["table_name"] for row in rows]
        if not existing_tables:
            return
        await conn.execute(
            f"TRUNCATE TABLE {', '.join(existing_tables)} RESTART IDENTITY CASCADE"
        )
    finally:
        await conn.close()


async def _flush_redis() -> None:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        await client.flushdb()
    except Exception:
        pass
    finally:
        await client.aclose()


async def _dispose_engine() -> None:
    await engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def apply_migrations() -> None:
    backend_root = Path(__file__).resolve().parents[1]
    config = Config(str(backend_root / "alembic.ini"))
    config.set_main_option("script_location", str(backend_root / "alembic"))
    command.upgrade(config, "head")


@pytest.fixture(autouse=True)
def disable_slowapi_limiter() -> Generator[None, None, None]:
    previous = limiter.enabled
    limiter.enabled = False
    yield
    limiter.enabled = previous


@pytest.fixture(autouse=True)
def force_local_auth_mode() -> Generator[None, None, None]:
    previous_provider = settings.AUTH_PROVIDER
    previous_local_enabled = settings.AUTH_LOCAL_ENABLED
    settings.AUTH_PROVIDER = "local"
    settings.AUTH_LOCAL_ENABLED = True
    yield
    settings.AUTH_PROVIDER = previous_provider
    settings.AUTH_LOCAL_ENABLED = previous_local_enabled


@pytest.fixture(autouse=True)
def isolate_state() -> Generator[None, None, None]:
    asyncio.run(_dispose_engine())
    asyncio.run(_truncate_tables())
    asyncio.run(_flush_redis())
    yield
    asyncio.run(_dispose_engine())
    asyncio.run(_truncate_tables())
    asyncio.run(_flush_redis())


@pytest.fixture()
def client() -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        yield test_client
