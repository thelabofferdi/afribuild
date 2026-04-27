from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from typing import Any

from redis.asyncio import from_url
from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.observability import incr_map_heat_cache_event
from app.core.responses import ErrorCode
from app.models.events import AuditLog
from app.models.osm import OsmFeature
from app.models.privacy import PublicMobilityTileV2, PublicZoneLabelStatus, PublicZoneLabelV1, UserGpsConsent

_logger = logging.getLogger(__name__)

_PII_EMAIL_RE = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
_PII_PHONE_RE = re.compile(r"\+?[0-9][0-9\-\s]{7,}")


def _cache_key(
    *,
    min_lat: float,
    max_lat: float,
    min_lng: float,
    max_lng: float,
    since_hours: int,
    window_minutes: int,
    mode: str | None,
    limit: int,
) -> str:
    payload = {
        "min_lat": round(min_lat, 5),
        "max_lat": round(max_lat, 5),
        "min_lng": round(min_lng, 5),
        "max_lng": round(max_lng, 5),
        "since_hours": int(since_hours),
        "window_minutes": int(window_minutes),
        "mode": str(mode or "*"),
        "limit": int(limit),
    }
    digest = hashlib.sha256(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).hexdigest()
    return f"map:heat:traffic:{digest}"


async def _get_cached(cache_key: str) -> dict[str, Any] | None:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        raw = await client.get(cache_key)
    except RedisError:
        incr_map_heat_cache_event(outcome="redis_error")
        return None
    finally:
        with suppress(Exception):
            await client.aclose()

    if not raw:
        incr_map_heat_cache_event(outcome="miss")
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        incr_map_heat_cache_event(outcome="decode_error")
        return None
    if not isinstance(payload, dict):
        incr_map_heat_cache_event(outcome="decode_error")
        return None

    meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
    payload["meta"] = {
        **meta,
        "cached": True,
    }
    incr_map_heat_cache_event(outcome="hit")
    return payload


async def _set_cached(cache_key: str, payload: dict[str, Any]) -> None:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        await client.set(
            cache_key,
            json.dumps(payload, separators=(",", ":"), sort_keys=True),
            ex=max(30, int(settings.MAP_HEAT_CACHE_TTL_SECONDS)),
        )
        incr_map_heat_cache_event(outcome="store_ok")
    except RedisError:
        incr_map_heat_cache_event(outcome="store_error")
        return
    finally:
        with suppress(Exception):
            await client.aclose()


async def compute_public_traffic_heat(
    db: AsyncSession,
    *,
    min_lat: float,
    max_lat: float,
    min_lng: float,
    max_lng: float,
    since_hours: int,
    window_minutes: int,
    mode: str | None,
    limit: int,
) -> dict[str, Any]:
    effective_window = max(
        int(settings.GPS_PUBLIC_MIN_WINDOW_MINUTES),
        int(window_minutes),
    )
    k_min = max(1, int(settings.GPS_PUBLIC_K_ANONYMITY_MIN))
    min_contributors = max(1, int(settings.GPS_PUBLIC_MIN_CONTRIBUTORS))

    cache_key = _cache_key(
        min_lat=min_lat,
        max_lat=max_lat,
        min_lng=min_lng,
        max_lng=max_lng,
        since_hours=since_hours,
        window_minutes=effective_window,
        mode=mode,
        limit=limit,
    )
    cached = await _get_cached(cache_key)
    if cached is not None:
        return cached

    cutoff = datetime.now(timezone.utc) - timedelta(hours=max(1, int(since_hours)))
    max_rows = max(500, int(settings.MAP_HEAT_MAX_POINTS))
    stmt = (
        select(
            PublicMobilityTileV2.tile_key,
            PublicMobilityTileV2.segment_key,
            PublicMobilityTileV2.window_start,
            PublicMobilityTileV2.window_minutes,
            PublicMobilityTileV2.mode,
            PublicMobilityTileV2.point_count,
            PublicMobilityTileV2.contributor_count,
            PublicMobilityTileV2.speed_sum,
            PublicMobilityTileV2.speed_samples,
            PublicMobilityTileV2.center_lat,
            PublicMobilityTileV2.center_lng,
        )
        .where(
            PublicMobilityTileV2.window_start >= cutoff,
            PublicMobilityTileV2.center_lat.is_not(None),
            PublicMobilityTileV2.center_lng.is_not(None),
            PublicMobilityTileV2.center_lat.between(min_lat, max_lat),
            PublicMobilityTileV2.center_lng.between(min_lng, max_lng),
            PublicMobilityTileV2.window_minutes == effective_window,
        )
        .order_by(PublicMobilityTileV2.window_start.asc())
        .limit(max_rows)
    )
    if mode:
        stmt = stmt.where(PublicMobilityTileV2.mode == str(mode))

    rows = (await db.execute(stmt)).all()
    items: list[dict[str, Any]] = []
    for (
        tile_key,
        segment_key,
        window_start,
        _window_minutes,
        mode_value,
        point_count,
        contributor_count,
        speed_sum,
        speed_samples,
        center_lat,
        center_lng,
    ) in rows:
        point_count = int(point_count or 0)
        contributor_count = int(contributor_count or 0)
        if point_count < k_min or contributor_count < min_contributors:
            continue

        avg_speed = None
        if int(speed_samples or 0) > 0:
            avg_speed = float(speed_sum or 0.0) / max(1, int(speed_samples or 0))

        intensity = min(1.0, point_count / max(k_min * 3.0, 1.0))
        items.append(
            {
                "tile_key": str(tile_key),
                "segment_key": str(segment_key),
                "window_start": window_start.astimezone(timezone.utc).isoformat(),
                "window_minutes": effective_window,
                "mode": str(mode_value),
                "point_count": point_count,
                "contributor_count": contributor_count,
                "avg_speed_kph": round(float(avg_speed), 3) if avg_speed is not None else None,
                "intensity": round(float(intensity), 4),
                "center_lat": round(float(center_lat), 4) if center_lat is not None else None,
                "center_lng": round(float(center_lng), 4) if center_lng is not None else None,
            }
        )

    items.sort(key=lambda row: (-int(row["point_count"]), str(row["tile_key"]), str(row["segment_key"])))
    output = {
        "items": items[: max(1, min(int(limit), 500))],
        "meta": {
            "total_count": len(items),
            "cached": False,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "inputs": {
                "min_lat": min_lat,
                "max_lat": max_lat,
                "min_lng": min_lng,
                "max_lng": max_lng,
                "since_hours": since_hours,
                "window_minutes": effective_window,
                "requested_window_minutes": window_minutes,
                "mode": mode,
                "limit": limit,
                "k_anonymity": k_min,
                "min_contributors": min_contributors,
            },
        },
    }
    await _set_cached(cache_key, output)
    return output


def _contains_pii(value: str | None) -> bool:
    if not value:
        return False
    return bool(_PII_EMAIL_RE.search(value) or _PII_PHONE_RE.search(value))


def _to_zone_public_dict(zone: PublicZoneLabelV1) -> dict[str, Any]:
    return {
        "id": str(zone.id),
        "status": str(zone.status),
        "title": zone.title,
        "slug": zone.slug,
        "description": zone.description,
        "lat": float(zone.lat),
        "lng": float(zone.lng),
        "radius_m": int(zone.radius_m),
        "category": zone.category,
        "confidence": float(zone.confidence) if zone.confidence is not None else None,
        "tags": list(zone.tags or []),
        "source_note": zone.source_note,
        "published_at": zone.published_at.astimezone(timezone.utc).isoformat() if zone.published_at else None,
        "created_at": zone.created_at.astimezone(timezone.utc).isoformat(),
    }


def _slugify(value: str) -> str:
    lowered = value.strip().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", lowered).strip("-")
    return slug[:140] or "zone"


def _normalize_tags(tags: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for value in tags:
        normalized = value.strip().lower()
        if not normalized:
            continue
        if _contains_pii(normalized):
            continue
        normalized = normalized[:40]
        if normalized in seen:
            continue
        seen.add(normalized)
        out.append(normalized)
    return out


async def create_public_zone_label(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    title: str,
    description: str | None,
    lat: float,
    lng: float,
    radius_m: int,
    category: str,
    tags: list[str],
    source_note: str | None,
    request_id: str | None,
) -> dict[str, Any]:
    consent = await db.get(UserGpsConsent, user_id)
    if consent is None or not bool(consent.public_contribution_enabled):
        raise AppError(
            ErrorCode.FORBIDDEN,
            "Public contribution mode must be enabled to create public zone labels",
        )

    if _contains_pii(title) or _contains_pii(description) or _contains_pii(source_note):
        raise AppError(ErrorCode.VALIDATION_ERROR, "Zone label contains disallowed personal data")

    normalized_title = title.strip()
    normalized_description = description.strip() if description else None
    normalized_source = source_note.strip() if source_note else None
    normalized_category = category.strip().lower()[:50] if category.strip() else "zone"
    normalized_tags = _normalize_tags(tags)

    zone = PublicZoneLabelV1(
        id=uuid.uuid4(),
        created_by_user_id=user_id,
        status=PublicZoneLabelStatus.pending.value,
        title=normalized_title,
        slug=_slugify(normalized_title),
        description=normalized_description,
        lat=float(lat),
        lng=float(lng),
        radius_m=int(radius_m),
        category=normalized_category,
        confidence=None,
        tags=normalized_tags,
        source_note=normalized_source,
        published_at=None,
        rejection_reason=None,
    )
    db.add(zone)
    db.add(
        AuditLog(
            id=uuid.uuid4(),
            actor_id=user_id,
            action="map.public_zone_label.created",
            resource_type="public_zone_label_v1",
            resource_id=str(zone.id),
            payload={
                "status": zone.status,
                "slug": zone.slug,
                "category": zone.category,
                "radius_m": zone.radius_m,
            },
            request_id=request_id,
        )
    )
    await db.commit()
    await db.refresh(zone)
    return _to_zone_public_dict(zone)


async def suggest_zone_name_from_osm(
    db: AsyncSession,
    *,
    lat: float,
    lng: float,
    radius_m: int = 200,
) -> dict[str, str] | None:
    """
    Suggère un titre et description pour une zone à partir des POIs OSM voisins via IA.
    Retourne None si pas assez de POIs ou si l'IA échoue.
    """
    if not settings.ZONE_AI_SUGGESTION_ENABLED:
        return None

    query = (
        select(OsmFeature.name, OsmFeature.layer)
        .where(
            OsmFeature.name.is_not(None),
            OsmFeature.layer.in_(["poi", "transport"]),
            func.ST_DWithin(
                func.ST_Transform(OsmFeature.geom, 3857),
                func.ST_Transform(func.ST_SetSRID(func.ST_MakePoint(lng, lat), 4326), 3857),
                radius_m,
            ),
        )
        .limit(15)
    )
    rows = (await db.execute(query)).all()

    named_pois = [r.name.strip() for r in rows if r.name and r.name.strip()]
    if len(named_pois) < 2:
        return None

    poi_list = ", ".join(named_pois[:10])

    try:
        from app.services.ai_pipeline import _post_json  # noqa: PLC0415
        prompt = (
            f"Suggère un nom court (max 60 chars) et une description (max 120 chars) "
            f"en français pour une zone à Cotonou, Bénin, basée sur ces POI voisins: {poi_list}. "
            f'Réponds en JSON uniquement: {{"title": "...", "description": "..."}}'
        )
        result = await _post_json(
            "chat/completions",
            {
                "model": settings.AI_DEFAULT_MODEL,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": 120,
            },
        )
        content = result.get("choices", [{}])[0].get("message", {}).get("content", "")
        parsed = json.loads(content.strip())
        title = str(parsed.get("title", "")).strip()[:60]
        description = str(parsed.get("description", "")).strip()[:120]
        if title:
            return {"title": title, "description": description or None}
    except Exception:
        _logger.debug("suggest_zone_name_from_osm: AI suggestion failed", exc_info=True)

    return None


async def list_public_zone_labels(
    db: AsyncSession,
    *,
    min_lat: float | None,
    max_lat: float | None,
    min_lng: float | None,
    max_lng: float | None,
    category: str | None,
    limit: int,
) -> dict[str, Any]:
    stmt = (
        select(PublicZoneLabelV1)
        .where(PublicZoneLabelV1.status == PublicZoneLabelStatus.published.value)
        .order_by(PublicZoneLabelV1.published_at.desc(), PublicZoneLabelV1.created_at.desc())
        .limit(max(1, min(int(limit), 500)))
    )

    if min_lat is not None and max_lat is not None:
        stmt = stmt.where(PublicZoneLabelV1.lat.between(min_lat, max_lat))
    if min_lng is not None and max_lng is not None:
        stmt = stmt.where(PublicZoneLabelV1.lng.between(min_lng, max_lng))
    if category:
        stmt = stmt.where(PublicZoneLabelV1.category == category.strip().lower())

    rows = (await db.execute(stmt)).scalars().all()
    items = [_to_zone_public_dict(row) for row in rows]
    return {
        "items": items,
        "meta": {
            "count": len(items),
            "generated_at": datetime.now(timezone.utc).isoformat(),
        },
    }


async def list_user_zone_labels(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    status: str | None,
    limit: int,
) -> dict[str, Any]:
    stmt = (
        select(PublicZoneLabelV1)
        .where(PublicZoneLabelV1.created_by_user_id == user_id)
        .order_by(PublicZoneLabelV1.created_at.desc())
        .limit(max(1, min(int(limit), 200)))
    )
    if status:
        normalized = status.strip().lower()
        valid = {
            PublicZoneLabelStatus.pending.value,
            PublicZoneLabelStatus.published.value,
            PublicZoneLabelStatus.rejected.value,
        }
        if normalized not in valid:
            raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid status filter")
        stmt = stmt.where(PublicZoneLabelV1.status == normalized)

    rows = (await db.execute(stmt)).scalars().all()
    items = [_to_zone_public_dict(row) for row in rows]
    return {"items": items, "meta": {"count": len(items)}}


async def moderate_public_zone_label(
    db: AsyncSession,
    *,
    moderator_id: uuid.UUID,
    label_id: uuid.UUID,
    decision: str,
    reason_code: str,
    notes: str | None,
    confidence: float | None,
    request_id: str | None,
) -> dict[str, Any]:
    zone = await db.get(PublicZoneLabelV1, label_id)
    if zone is None:
        raise AppError(ErrorCode.NOT_FOUND, "Public zone label not found")

    normalized_decision = decision.strip().lower()
    now = datetime.now(timezone.utc)
    if normalized_decision == "publish":
        zone.status = PublicZoneLabelStatus.published.value
        zone.published_at = now
        zone.rejection_reason = None
        if confidence is not None:
            zone.confidence = float(confidence)
    elif normalized_decision == "reject":
        zone.status = PublicZoneLabelStatus.rejected.value
        zone.rejection_reason = notes or reason_code
    else:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid moderation decision")

    db.add(
        AuditLog(
            id=uuid.uuid4(),
            actor_id=moderator_id,
            action="map.public_zone_label.moderated",
            resource_type="public_zone_label_v1",
            resource_id=str(zone.id),
            payload={
                "decision": normalized_decision,
                "reason_code": reason_code,
                "notes": notes,
                "confidence": confidence,
            },
            request_id=request_id,
        )
    )
    await db.commit()
    await db.refresh(zone)
    return _to_zone_public_dict(zone)
