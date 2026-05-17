from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.responses import ApiResponse, ErrorCode
from app.db.session import get_db
from app.models.alerts import AlertEvent
from app.models.events import AuditLog


router = APIRouter(prefix="/partner", tags=["partner"])


def _configured_partner_keys() -> set[str]:
    return {key.strip() for key in str(settings.PARTNER_API_KEYS or "").split(",") if key.strip()}


def _require_partner_key(api_key: str | None) -> None:
    keys = _configured_partner_keys()
    if not keys or not api_key or api_key not in keys:
        raise AppError(ErrorCode.UNAUTHORIZED, "Invalid partner API key")


def _partner_key_hash(api_key: str) -> str:
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()


async def _audit_partner_event(
    db: AsyncSession,
    *,
    action: str,
    partner_key_hash: str,
    payload: dict,
) -> None:
    db.add(
        AuditLog(
            id=uuid.uuid4(),
            actor_id=None,
            action=action,
            resource_type="partner_api",
            resource_id=partner_key_hash,
            payload={"partner_key_hash": partner_key_hash, **payload},
        )
    )


async def _enforce_partner_quota(db: AsyncSession, *, api_key: str) -> str:
    partner_hash = _partner_key_hash(api_key)
    quota = int(settings.PARTNER_DAILY_QUOTA or 0)
    if quota <= 0:
        return partner_hash

    day_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    used = (
        await db.execute(
            select(AuditLog)
            .where(AuditLog.action == "partner.alerts.summary.read")
            .where(AuditLog.resource_id == partner_hash)
            .where(AuditLog.created_at >= day_start)
        )
    ).scalars().all()

    if len(used) >= quota:
        await _audit_partner_event(
            db,
            action="partner.quota.rate_limited",
            partner_key_hash=partner_hash,
            payload={"quota": quota, "used": len(used)},
        )
        await db.commit()
        raise AppError(ErrorCode.RATE_LIMITED, "Partner API daily quota exceeded")

    return partner_hash


@router.get("/alerts/summary", response_model=ApiResponse[dict])
async def partner_alerts_summary(
    x_partner_api_key: str | None = Header(None, alias="X-Partner-Api-Key"),
    min_lat: float | None = Query(None),
    max_lat: float | None = Query(None),
    min_lng: float | None = Query(None),
    max_lng: float | None = Query(None),
    limit: int = Query(500, ge=1, le=2000),
    db: AsyncSession = Depends(get_db),
):
    _require_partner_key(x_partner_api_key)
    partner_key_hash = await _enforce_partner_quota(db, api_key=x_partner_api_key or "")

    if any(value is not None for value in (min_lat, max_lat, min_lng, max_lng)):
        if None in (min_lat, max_lat, min_lng, max_lng) or min_lat > max_lat or min_lng > max_lng:
            raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid bbox")

    stmt = select(AlertEvent).order_by(AlertEvent.created_at.desc()).limit(limit)
    if min_lat is not None:
        stmt = stmt.where(
            AlertEvent.lat.is_not(None),
            AlertEvent.lng.is_not(None),
            AlertEvent.lat.between(min_lat, max_lat),
            AlertEvent.lng.between(min_lng, max_lng),
        )

    rows = (await db.execute(stmt)).scalars().all()

    by_category: dict[str, int] = {}
    by_severity: dict[str, int] = {}
    for row in rows:
        category = str(row.category or "unknown").strip() or "unknown"
        severity = str(row.severity or "unknown").strip() or "unknown"
        by_category[category] = by_category.get(category, 0) + 1
        by_severity[severity] = by_severity.get(severity, 0) + 1

    await _audit_partner_event(
        db,
        action="partner.alerts.summary.read",
        partner_key_hash=partner_key_hash,
        payload={
            "limit": limit,
            "bbox": {"min_lat": min_lat, "max_lat": max_lat, "min_lng": min_lng, "max_lng": max_lng},
            "total": len(rows),
        },
    )
    await db.commit()

    return ApiResponse(
        data={
            "total": len(rows),
            "by_category": [
                {"category": key, "count": value}
                for key, value in sorted(by_category.items(), key=lambda item: item[0])
            ],
            "by_severity": [
                {"severity": key, "count": value}
                for key, value in sorted(by_severity.items(), key=lambda item: item[0])
            ],
        }
    )
