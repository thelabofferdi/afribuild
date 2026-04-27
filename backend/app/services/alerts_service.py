from __future__ import annotations

import math
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.alerts import AlertEvent, AlertSubscription
from app.models.contribution import Contribution


def encode_alert_cursor(created_at: datetime, alert_id: uuid.UUID) -> str:
    ts = created_at.astimezone(timezone.utc).isoformat()
    return f"{ts}|{alert_id}"


def decode_alert_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    ts_raw, id_raw = cursor.rsplit("|", 1)
    ts = datetime.fromisoformat(ts_raw)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc), uuid.UUID(id_raw)


def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    earth_radius = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lng2 - lng1)
    a = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return earth_radius * c


def _normalize_categories(values: list[str]) -> set[str]:
    return {value.strip().lower() for value in values if value and value.strip()}


def _event_matches_subscription(event: AlertEvent, subscription: AlertSubscription) -> bool:
    if not subscription.is_active:
        return False

    sub_categories = _normalize_categories(subscription.categories or [])
    event_category = (event.category or "").strip().lower()
    if sub_categories and event_category not in sub_categories:
        return False

    if event.lat is None or event.lng is None:
        return False

    distance = _haversine_m(
        float(subscription.center_lat),
        float(subscription.center_lng),
        float(event.lat),
        float(event.lng),
    )
    return distance <= float(subscription.radius_m)


def _serialize_event(event: AlertEvent) -> dict[str, Any]:
    return {
        "id": str(event.id),
        "contribution_id": str(event.contribution_id) if event.contribution_id else None,
        "source": event.source,
        "category": event.category,
        "severity": event.severity,
        "lat": event.lat,
        "lng": event.lng,
        "payload": event.payload or {},
        "created_at": event.created_at.astimezone(timezone.utc).isoformat(),
    }


async def create_alert_for_contribution(
    db: AsyncSession,
    contribution: Contribution,
    source: str,
    payload: dict[str, Any] | None = None,
    severity: str | None = None,
) -> AlertEvent:
    event = AlertEvent(
        id=uuid.uuid4(),
        contribution_id=contribution.id,
        source=source,
        category=contribution.category,
        severity=severity,
        lat=contribution.lat,
        lng=contribution.lng,
        payload=payload or {},
    )
    db.add(event)
    await db.flush()
    return event


async def fetch_alerts_for_user(
    db: AsyncSession,
    user_id: uuid.UUID,
    cursor: str | None,
    limit: int,
) -> tuple[list[dict[str, Any]], str | None]:
    subscriptions = (
        await db.execute(
            select(AlertSubscription).where(
                AlertSubscription.user_id == user_id,
                AlertSubscription.is_active.is_(True),
            )
        )
    ).scalars().all()

    if not subscriptions:
        return [], None

    stmt = select(AlertEvent).order_by(AlertEvent.created_at.desc(), AlertEvent.id.desc())
    if cursor:
        cursor_ts, cursor_id = decode_alert_cursor(cursor)
        stmt = stmt.where(
            or_(
                AlertEvent.created_at < cursor_ts,
                and_(AlertEvent.created_at == cursor_ts, AlertEvent.id < cursor_id),
            )
        )

    rows = (await db.execute(stmt.limit(max(limit * 6, limit)))).scalars().all()

    matched: list[AlertEvent] = []
    for event in rows:
        if any(_event_matches_subscription(event, sub) for sub in subscriptions):
            matched.append(event)
        if len(matched) >= limit:
            break

    next_cursor = None
    if len(matched) == limit:
        last = matched[-1]
        next_cursor = encode_alert_cursor(last.created_at, last.id)

    return [_serialize_event(row) for row in matched], next_cursor


async def fetch_new_alerts_for_user(
    db: AsyncSession,
    user_id: uuid.UUID,
    after_ts: datetime,
    after_id: uuid.UUID,
    limit: int = 50,
) -> tuple[list[dict[str, Any]], tuple[datetime, uuid.UUID]]:
    subscriptions = (
        await db.execute(
            select(AlertSubscription).where(
                AlertSubscription.user_id == user_id,
                AlertSubscription.is_active.is_(True),
            )
        )
    ).scalars().all()

    if not subscriptions:
        return [], (after_ts, after_id)

    stmt = (
        select(AlertEvent)
        .where(
            or_(
                AlertEvent.created_at > after_ts,
                and_(AlertEvent.created_at == after_ts, AlertEvent.id > after_id),
            )
        )
        .order_by(AlertEvent.created_at.asc(), AlertEvent.id.asc())
        .limit(max(limit * 6, limit))
    )

    rows = (await db.execute(stmt)).scalars().all()
    matched: list[AlertEvent] = [
        event
        for event in rows
        if any(_event_matches_subscription(event, sub) for sub in subscriptions)
    ][:limit]

    if not matched:
        return [], (after_ts, after_id)

    watermark = (matched[-1].created_at, matched[-1].id)
    return [_serialize_event(row) for row in matched], watermark
