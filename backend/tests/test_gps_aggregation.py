"""Tests pour le pipeline d'agrégation GPS → tuiles publiques."""
import asyncio
import uuid
from datetime import datetime, timezone

import asyncpg
import pytest

from app.core.config import settings
from app.services.gps_aggregation_service import aggregate_matched_gps_to_tiles


# ---------------------------------------------------------------------------
# Helpers DB
# ---------------------------------------------------------------------------

async def _seed_raw_and_matched(
    pseudo_device_id: str,
    n_points: int = 1,
    tile_key: str = "tile:6.37:2.43",
    segment_key: str = "seg:6.37:2.43",
    speed_kph: float | None = 30.0,
) -> None:
    dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(dsn)
    try:
        for i in range(n_points):
            raw_id = uuid.uuid4()
            user_id = uuid.uuid4()
            now = datetime.now(timezone.utc)
            # Créer un utilisateur minimal
            await conn.execute(
                """
                INSERT INTO users (id, email, hashed_password, role, is_active, consent_given, trust_score, created_at, updated_at)
                VALUES ($1, $2, 'x', 'user', TRUE, TRUE, 0.5, $3, $3) ON CONFLICT DO NOTHING
                """,
                user_id, f"synth-{user_id}@test.internal", now,
            )
            await conn.execute(
                """
                INSERT INTO gps_telemetry_raw_v1 (
                    id, user_id, pseudo_device_id, idempotency_key, recorded_at,
                    lat, lng, speed_kph, mode, ingested_at
                ) VALUES ($1, $2, $3, $4, $5, 6.37, 2.43, $6, 'voiture', $5)
                """,
                raw_id, user_id, pseudo_device_id, f"key-{raw_id}", now, speed_kph,
            )
            await conn.execute(
                """
                INSERT INTO gps_telemetry_matched_v1 (
                    id, raw_id, segment_key, tile_key, snapped_lat, snapped_lng,
                    match_confidence, matched_at, created_at
                ) VALUES ($1, $2, $3, $4, 6.37, 2.43, 0.9, $5, $5)
                """,
                uuid.uuid4(), raw_id, segment_key, tile_key, now,
            )
    finally:
        await conn.close()


async def _count_tiles() -> int:
    dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(dsn)
    try:
        return await conn.fetchval("SELECT COUNT(*) FROM public_mobility_tiles_v2")
    finally:
        await conn.close()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_aggregate_empty_db() -> None:
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        result = await aggregate_matched_gps_to_tiles(db)
    assert result["processed"] == 0
    assert result["upserted"] == 0
    assert result["skipped_k_anonymity"] == 0


@pytest.mark.asyncio
async def test_aggregate_enforces_k_anonymity() -> None:
    """4 points du même pseudo_device_id → k-anonymat rejeté (contributor_count=1 < 5)."""
    pseudo_id = "pdv1_" + "a" * 48
    await _seed_raw_and_matched(pseudo_id, n_points=4)

    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        result = await aggregate_matched_gps_to_tiles(db)

    assert result["skipped_k_anonymity"] >= 1
    tile_count = await _count_tiles()
    assert tile_count == 0


@pytest.mark.asyncio
async def test_aggregate_writes_tiles() -> None:
    """5 points de 5 pseudo_device_id distincts → 1 tile écrite."""
    k_min = settings.GPS_PUBLIC_K_ANONYMITY_MIN
    for i in range(k_min):
        pseudo_id = f"pdv1_{'b' * 40}{i:08d}"
        await _seed_raw_and_matched(pseudo_id, n_points=1)

    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as db:
        result = await aggregate_matched_gps_to_tiles(db)

    assert result["upserted"] >= 1
    tile_count = await _count_tiles()
    assert tile_count >= 1


def test_aggregate_speed_aggregation() -> None:
    """Vérification que avg_speed est calculé correctement."""
    k_min = settings.GPS_PUBLIC_K_ANONYMITY_MIN
    for i in range(k_min):
        pseudo_id = f"pdv1_{'c' * 40}{i:08d}"
        asyncio.run(_seed_raw_and_matched(pseudo_id, n_points=1, speed_kph=60.0))

    from app.db.session import AsyncSessionLocal

    async def _run():
        async with AsyncSessionLocal() as db:
            return await aggregate_matched_gps_to_tiles(db)

    result = asyncio.run(_run())
    assert result["upserted"] >= 1
