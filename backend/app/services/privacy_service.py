from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections import defaultdict
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from typing import Any

from redis.asyncio import from_url
from redis.exceptions import RedisError
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.responses import ErrorCode
from app.models.events import AuditLog
from app.models.privacy import (
    ConsentEventV1,
    GpsTelemetryRawV1,
    NavigationSessionV1,
    PlaceSearchHistoryV1,
    SavedPlaceV1,
    TripSessionV1,
    UserGpsConsent,
)


_PII_EMAIL_RE = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
_PII_PHONE_RE = re.compile(r"\+?[0-9][0-9\-\s]{7,}")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def to_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return ensure_utc(value).isoformat()


def consent_to_dict(consent: UserGpsConsent | None) -> dict[str, Any]:
    if consent is None:
        return {
            "enabled": False,
            "private_tracking_enabled": False,
            "public_contribution_enabled": False,
            "consent_version": None,
            "source": None,
            "updated_at": None,
            "last_enabled_at": None,
            "last_disabled_at": None,
        }

    return {
        "enabled": bool(consent.enabled),
        "private_tracking_enabled": bool(consent.private_tracking_enabled),
        "public_contribution_enabled": bool(consent.public_contribution_enabled),
        "consent_version": consent.consent_version,
        "source": consent.source,
        "updated_at": to_iso(consent.updated_at),
        "last_enabled_at": to_iso(consent.last_enabled_at),
        "last_disabled_at": to_iso(consent.last_disabled_at),
    }


def privacy_modes_to_dict(consent: UserGpsConsent | None) -> dict[str, Any]:
    if consent is None:
        return {
            "private_tracking_enabled": False,
            "public_contribution_enabled": False,
            "consent_version": None,
            "source": None,
            "updated_at": None,
            "private_last_enabled_at": None,
            "private_last_disabled_at": None,
        }

    return {
        "private_tracking_enabled": bool(consent.private_tracking_enabled),
        "public_contribution_enabled": bool(consent.public_contribution_enabled),
        "consent_version": consent.consent_version,
        "source": consent.source,
        "updated_at": to_iso(consent.updated_at),
        "private_last_enabled_at": to_iso(consent.last_enabled_at),
        "private_last_disabled_at": to_iso(consent.last_disabled_at),
    }


async def get_gps_consent(db: AsyncSession, user_id: uuid.UUID) -> UserGpsConsent | None:
    return await db.get(UserGpsConsent, user_id)


async def is_gps_consent_enabled(db: AsyncSession, user_id: uuid.UUID) -> bool:
    consent = await get_gps_consent(db, user_id)
    return bool(consent and consent.private_tracking_enabled)


async def upsert_gps_consent(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    enabled: bool,
    consent_version: str,
    source: str,
    request_id: str | None,
) -> dict[str, Any]:
    current = await get_gps_consent(db, user_id)
    await upsert_privacy_modes(
        db,
        user_id=user_id,
        private_tracking_enabled=enabled,
        public_contribution_enabled=(bool(current.public_contribution_enabled) if current is not None else enabled),
        consent_version=consent_version,
        source=source,
        request_id=request_id,
        audit_action="privacy.gps_consent.updated",
    )
    refreshed = await get_gps_consent(db, user_id)
    return consent_to_dict(refreshed)


async def upsert_privacy_modes(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    private_tracking_enabled: bool,
    public_contribution_enabled: bool,
    consent_version: str,
    source: str,
    request_id: str | None,
    audit_action: str = "privacy.modes.updated",
) -> dict[str, Any]:
    current = await get_gps_consent(db, user_id)
    ts = now_utc()

    if current is None:
        current = UserGpsConsent(
            user_id=user_id,
            enabled=private_tracking_enabled,
            private_tracking_enabled=private_tracking_enabled,
            public_contribution_enabled=public_contribution_enabled,
            consent_version=consent_version,
            source=source,
            last_enabled_at=ts if private_tracking_enabled else None,
            last_disabled_at=ts if not private_tracking_enabled else None,
        )
        db.add(current)
    else:
        current.enabled = private_tracking_enabled
        current.private_tracking_enabled = private_tracking_enabled
        current.public_contribution_enabled = public_contribution_enabled
        current.consent_version = consent_version
        current.source = source
        if private_tracking_enabled:
            current.last_enabled_at = ts
        else:
            current.last_disabled_at = ts

    db.add(
        ConsentEventV1(
            id=uuid.uuid4(),
            user_id=user_id,
            private_tracking_enabled=private_tracking_enabled,
            public_contribution_enabled=public_contribution_enabled,
            consent_version=consent_version,
            source=source,
            request_id=request_id,
        )
    )

    db.add(
        AuditLog(
            id=uuid.uuid4(),
            actor_id=user_id,
            action=audit_action,
            resource_type="user_gps_consent",
            resource_id=str(user_id),
            payload={
                "private_tracking_enabled": private_tracking_enabled,
                "public_contribution_enabled": public_contribution_enabled,
                "consent_version": consent_version,
                "source": source,
            },
            request_id=request_id,
        )
    )
    await db.commit()
    await db.refresh(current)
    return privacy_modes_to_dict(current)


def build_pseudo_device_id(*, user_id: uuid.UUID, recorded_at: datetime) -> str:
    ts = ensure_utc(recorded_at)
    window_seconds = max(1, int(settings.GPS_PSEUDO_ROTATION_HOURS)) * 3600
    bucket = int(ts.timestamp()) // window_seconds
    digest = hashlib.sha256(
        f"{settings.SECRET_KEY}:{user_id}:{bucket}".encode("utf-8")
    ).hexdigest()
    return f"pdv1_{digest[:48]}"


def _sanitize_trip_hint(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip()
    if not normalized:
        return None
    if _PII_EMAIL_RE.search(normalized) or _PII_PHONE_RE.search(normalized):
        return None
    return normalized[:120]


def _idempotency_cache_key(user_id: uuid.UUID, idempotency_key: str) -> str:
    digest = hashlib.sha256(idempotency_key.strip().encode("utf-8")).hexdigest()
    return f"telemetry:gps:idem:v1:{user_id}:{digest}"


async def get_idempotency_result(user_id: uuid.UUID, idempotency_key: str) -> dict[str, Any] | None:
    cache_key = _idempotency_cache_key(user_id, idempotency_key)
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        raw = await client.get(cache_key)
    except RedisError as exc:
        raise AppError(ErrorCode.RATE_LIMITED, "Telemetry idempotency unavailable, retry later") from exc
    finally:
        with suppress(Exception):
            await client.aclose()

    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    return payload


async def set_idempotency_result(user_id: uuid.UUID, idempotency_key: str, payload: dict[str, Any]) -> None:
    cache_key = _idempotency_cache_key(user_id, idempotency_key)
    client = from_url(settings.REDIS_URL, decode_responses=True)
    ttl_seconds = max(1, int(settings.GPS_IDEMPOTENCY_TTL_HOURS)) * 3600
    try:
        await client.set(cache_key, json.dumps(payload, sort_keys=True), ex=ttl_seconds)
    except RedisError as exc:
        raise AppError(ErrorCode.RATE_LIMITED, "Telemetry idempotency unavailable, retry later") from exc
    finally:
        with suppress(Exception):
            await client.aclose()


async def ingest_gps_telemetry_batch(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    idempotency_key: str,
    points: list[dict[str, Any]],
) -> dict[str, Any]:
    retention_cutoff = now_utc() - timedelta(days=max(1, int(settings.GPS_RAW_RETENTION_DAYS)))
    future_cutoff = now_utc() + timedelta(minutes=5)

    rows: list[dict[str, Any]] = []
    reasons: defaultdict[str, int] = defaultdict(int)

    for point in points:
        recorded_at = ensure_utc(point["recorded_at"])

        if recorded_at < retention_cutoff:
            reasons["recorded_at_too_old"] += 1
            continue
        if recorded_at > future_cutoff:
            reasons["recorded_at_in_future"] += 1
            continue

        accuracy_m = point.get("accuracy_m")
        if accuracy_m is not None and float(accuracy_m) > float(settings.GPS_MAX_ACCURACY_M):
            reasons["accuracy_above_threshold"] += 1
            continue

        rows.append(
            {
                "user_id": user_id,
                "pseudo_device_id": build_pseudo_device_id(user_id=user_id, recorded_at=recorded_at),
                "idempotency_key": idempotency_key,
                "recorded_at": recorded_at,
                "lat": float(point["lat"]),
                "lng": float(point["lng"]),
                "speed_kph": (float(point["speed_kph"]) if point.get("speed_kph") is not None else None),
                "heading": (float(point["heading"]) if point.get("heading") is not None else None),
                "accuracy_m": (float(accuracy_m) if accuracy_m is not None else None),
                "mode": str(point.get("mode") or "voiture"),
                "trip_hint": _sanitize_trip_hint(point.get("trip_hint")),
                "payload": None,
            }
        )

    inserted_count = 0
    duplicate_count = 0
    if rows:
        stmt = (
            pg_insert(GpsTelemetryRawV1)
            .values(rows)
            .on_conflict_do_nothing(constraint="uq_gps_telemetry_raw_v1_pseudo_recorded_loc_mode")
            .returning(GpsTelemetryRawV1.id)
        )
        inserted_ids = (await db.execute(stmt)).scalars().all()
        inserted_count = len(inserted_ids)
        duplicate_count = max(0, len(rows) - inserted_count)

    if duplicate_count:
        reasons["duplicate"] += duplicate_count

    rejected_count = int(sum(reasons.values()))
    return {
        "accepted_count": int(inserted_count),
        "rejected_count": rejected_count,
        "rejection_reasons": dict(sorted(reasons.items())),
        "batch_size": len(points),
    }


async def purge_gps_telemetry_retention(db: AsyncSession) -> int:
    cutoff = now_utc() - timedelta(days=max(1, int(settings.GPS_RAW_RETENTION_DAYS)))
    stmt = select(GpsTelemetryRawV1.id).where(GpsTelemetryRawV1.recorded_at < cutoff).limit(10_000)
    ids = (await db.execute(stmt)).scalars().all()
    if not ids:
        return 0
    await db.execute(delete(GpsTelemetryRawV1).where(GpsTelemetryRawV1.id.in_(ids)))
    await db.commit()
    return len(ids)


async def purge_user_private_data(db: AsyncSession, *, user_id: uuid.UUID) -> dict[str, int]:
    deleted_navigation = await db.execute(delete(NavigationSessionV1).where(NavigationSessionV1.user_id == user_id))
    deleted_saved_places = await db.execute(delete(SavedPlaceV1).where(SavedPlaceV1.user_id == user_id))
    deleted_search_history = await db.execute(delete(PlaceSearchHistoryV1).where(PlaceSearchHistoryV1.user_id == user_id))
    deleted_trips = await db.execute(delete(TripSessionV1).where(TripSessionV1.user_id == user_id))
    deleted_telemetry = await db.execute(delete(GpsTelemetryRawV1).where(GpsTelemetryRawV1.user_id == user_id))

    consent = await get_gps_consent(db, user_id)
    if consent is not None:
        consent.enabled = False
        consent.private_tracking_enabled = False
        consent.public_contribution_enabled = False
        consent.last_disabled_at = now_utc()

    await db.commit()
    return {
        "gps_telemetry_raw_v1": int(deleted_telemetry.rowcount or 0),
        "trip_sessions_v1": int(deleted_trips.rowcount or 0),
        "place_search_history_v1": int(deleted_search_history.rowcount or 0),
        "saved_places_v1": int(deleted_saved_places.rowcount or 0),
        "navigation_sessions_v1": int(deleted_navigation.rowcount or 0),
    }
