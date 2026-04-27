"""
GPS Aggregation Service — pipeline GPS matched → tuiles publiques anonymisées.

Flux :
  GpsTelemetryMatchedV1 (map-matchés)
      → grouper par (tile_key, segment_key, window_1h, mode)
      → filtrer k-anonymat (contributor_count >= GPS_PUBLIC_K_ANONYMITY_MIN)
      → upsert PublicMobilityTileV2
"""
from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.privacy import GpsTelemetryMatchedV1, GpsTelemetryRawV1, PublicMobilityTileV2

logger = logging.getLogger(__name__)


def _window_start(recorded_at: datetime, window_minutes: int) -> datetime:
    """Tronque recorded_at au début du bucket de window_minutes minutes."""
    ts = recorded_at.astimezone(timezone.utc)
    total_minutes = ts.hour * 60 + ts.minute
    bucket_start_minute = (total_minutes // window_minutes) * window_minutes
    return ts.replace(
        hour=bucket_start_minute // 60,
        minute=bucket_start_minute % 60,
        second=0,
        microsecond=0,
    )


async def aggregate_matched_gps_to_tiles(
    db: AsyncSession,
    *,
    limit: int | None = None,
) -> dict[str, Any]:
    """
    Agrège les points GPS map-matchés en tuiles publiques avec k-anonymat.

    Retourne {"processed": int, "upserted": int, "skipped_k_anonymity": int}.
    """
    effective_limit = limit if limit is not None else settings.GPS_AGG_BATCH_LIMIT
    window_minutes = settings.GPS_AGG_WINDOW_MINUTES
    k_min = settings.GPS_PUBLIC_K_ANONYMITY_MIN

    stmt = (
        select(
            GpsTelemetryMatchedV1.tile_key,
            GpsTelemetryMatchedV1.segment_key,
            GpsTelemetryMatchedV1.snapped_lat,
            GpsTelemetryMatchedV1.snapped_lng,
            GpsTelemetryMatchedV1.match_confidence,
            GpsTelemetryRawV1.pseudo_device_id,
            GpsTelemetryRawV1.speed_kph,
            GpsTelemetryRawV1.mode,
            GpsTelemetryRawV1.recorded_at,
        )
        .join(GpsTelemetryRawV1, GpsTelemetryMatchedV1.raw_id == GpsTelemetryRawV1.id)
        .limit(effective_limit)
    )

    rows = (await db.execute(stmt)).all()

    if not rows:
        return {"processed": 0, "upserted": 0, "skipped_k_anonymity": 0}

    # Grouper en Python par (tile_key, segment_key, window_start, mode)
    groups: dict[tuple, dict[str, Any]] = defaultdict(lambda: {
        "pseudo_ids": set(),
        "speed_sum": 0.0,
        "speed_samples": 0,
        "lats": [],
        "lngs": [],
        "point_count": 0,
    })

    for row in rows:
        w_start = _window_start(row.recorded_at, window_minutes)
        key = (row.tile_key, row.segment_key, w_start, row.mode or "voiture")
        g = groups[key]
        g["pseudo_ids"].add(row.pseudo_device_id)
        g["point_count"] += 1
        g["lats"].append(row.snapped_lat)
        g["lngs"].append(row.snapped_lng)
        if row.speed_kph is not None:
            g["speed_sum"] += float(row.speed_kph)
            g["speed_samples"] += 1

    processed = len(rows)
    skipped = 0
    upserted = 0

    for (tile_key, segment_key, w_start, mode), g in groups.items():
        contributor_count = len(g["pseudo_ids"])

        if contributor_count < k_min:
            skipped += 1
            continue

        center_lat = sum(g["lats"]) / len(g["lats"])
        center_lng = sum(g["lngs"]) / len(g["lngs"])

        insert_stmt = pg_insert(PublicMobilityTileV2).values(
            id=uuid.uuid4(),
            tile_key=tile_key,
            segment_key=segment_key,
            window_start=w_start,
            window_minutes=window_minutes,
            mode=mode,
            point_count=g["point_count"],
            contributor_count=contributor_count,
            speed_sum=g["speed_sum"],
            speed_samples=g["speed_samples"],
            center_lat=center_lat,
            center_lng=center_lng,
            updated_at=datetime.now(timezone.utc),
        ).on_conflict_do_update(
            constraint="uq_public_mobility_tiles_v2_key_window_mode",
            set_={
                "point_count": PublicMobilityTileV2.point_count + g["point_count"],
                "contributor_count": PublicMobilityTileV2.contributor_count + contributor_count,
                "speed_sum": PublicMobilityTileV2.speed_sum + g["speed_sum"],
                "speed_samples": PublicMobilityTileV2.speed_samples + g["speed_samples"],
                "center_lat": center_lat,
                "center_lng": center_lng,
                "updated_at": datetime.now(timezone.utc),
            },
        )

        await db.execute(insert_stmt)
        upserted += 1

    await db.commit()

    logger.info(
        "gps_aggregation: processed=%d upserted=%d skipped_k_anon=%d",
        processed,
        upserted,
        skipped,
    )
    return {"processed": processed, "upserted": upserted, "skipped_k_anonymity": skipped}
