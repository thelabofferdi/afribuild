"""Dashboard routes for personal stats and moderation observability."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, require_role
from app.core.limiter import limiter
from app.core.responses import ApiResponse
from app.db.session import get_db
from app.models.contribution import Contribution, ContributionStatus
from app.models.events import AuditLog
from app.models.restrictions import UserRestriction
from app.models.user import User, UserRole
from app.services.dashboard_service import get_dashboard

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


class LiftRestrictionRequest(BaseModel):
    notes: str | None = None

ABUSE_AUDIT_ACTIONS = {
    "contribution.cooldown.rate_limited",
    "contribution.restriction.rate_limited",
}


def _abuse_event_out(row: AuditLog) -> dict:
    return {
        "id": str(row.id),
        "actor_id": str(row.actor_id) if row.actor_id else None,
        "action": row.action,
        "resource_type": row.resource_type,
        "resource_id": row.resource_id,
        "payload": row.payload or {},
        "created_at": row.created_at.isoformat(),
    }


def _suspect_contribution_out(row: Contribution) -> dict:
    reasons = []
    if row.status == ContributionStatus.human_review:
        reasons.append("human_review")
    if float(row.spam_risk or 0.0) >= 0.7:
        reasons.append("high_spam_risk")

    return {
        "id": str(row.id),
        "author_id": str(row.author_id),
        "title": row.title,
        "category": row.category,
        "status": row.status.value,
        "lat": row.lat,
        "lng": row.lng,
        "spam_risk": row.spam_risk,
        "quality_score": row.quality_score,
        "created_at": row.created_at.isoformat(),
        "reasons": reasons,
    }


def _abuse_aggregates(rows: list[Contribution]) -> dict:
    by_category: dict[str, int] = {}
    by_zone: dict[str, dict] = {}

    for row in rows:
        category = str(row.category or "unknown").strip() or "unknown"
        by_category[category] = by_category.get(category, 0) + 1

        if row.lat is None or row.lng is None:
            continue

        zone_key = f"{round(float(row.lat), 2)}:{round(float(row.lng), 2)}"
        zone = by_zone.setdefault(
            zone_key,
            {
                "zone_key": zone_key,
                "center_lat": round(float(row.lat), 2),
                "center_lng": round(float(row.lng), 2),
                "count": 0,
                "max_spam_risk": 0.0,
            },
        )
        zone["count"] += 1
        zone["max_spam_risk"] = max(float(zone["max_spam_risk"]), float(row.spam_risk or 0.0))

    categories = [
        {"category": category, "count": count}
        for category, count in sorted(by_category.items(), key=lambda item: (-item[1], item[0]))
    ]
    zones = sorted(by_zone.values(), key=lambda item: (-int(item["count"]), -float(item["max_spam_risk"]), item["zone_key"]))
    return {"by_category": categories, "by_zone": zones}


def _restriction_out(row: UserRestriction) -> dict:
    return {
        "id": str(row.id),
        "user_id": str(row.user_id),
        "reason_code": row.reason_code,
        "source": row.source,
        "notes": row.notes,
        "starts_at": row.starts_at.isoformat(),
        "expires_at": row.expires_at.isoformat(),
        "lifted_at": row.lifted_at.isoformat() if row.lifted_at else None,
        "lifted_by_user_id": str(row.lifted_by_user_id) if row.lifted_by_user_id else None,
        "created_at": row.created_at.isoformat(),
    }


@router.get("/abuse", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def abuse_overview(
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    moderator: User = Depends(require_role(UserRole.moderator, UserRole.admin)),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, moderator)

    events = (
        await db.execute(
            select(AuditLog)
            .where(AuditLog.action.in_(ABUSE_AUDIT_ACTIONS))
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(limit)
        )
    ).scalars().all()

    suspect_contributions = (
        await db.execute(
            select(Contribution)
            .where(
                or_(
                    Contribution.status == ContributionStatus.human_review,
                    Contribution.spam_risk >= 0.7,
                )
            )
            .order_by(Contribution.created_at.desc(), Contribution.id.desc())
            .limit(limit)
        )
    ).scalars().all()

    return ApiResponse(
        data={
            "abuse_events": [_abuse_event_out(row) for row in events],
            "suspect_contributions": [_suspect_contribution_out(row) for row in suspect_contributions],
            "aggregates": _abuse_aggregates(suspect_contributions),
            "meta": {
                "limit": limit,
                "abuse_events_count": len(events),
                "suspect_contributions_count": len(suspect_contributions),
            },
        }
    )


@router.get("/restrictions", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def list_user_restrictions(
    request: Request,
    active_only: bool = Query(True),
    limit: int = Query(50, ge=1, le=200),
    admin_user: User = Depends(require_role(UserRole.moderator, UserRole.admin)),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, admin_user)
    now = datetime.now(timezone.utc)
    stmt = select(UserRestriction).order_by(UserRestriction.created_at.desc(), UserRestriction.id.desc()).limit(limit)
    if active_only:
        stmt = stmt.where(UserRestriction.lifted_at.is_(None), UserRestriction.expires_at > now)

    rows = (await db.execute(stmt)).scalars().all()
    return ApiResponse(data={"items": [_restriction_out(row) for row in rows], "meta": {"count": len(rows), "active_only": active_only}})


@router.post("/restrictions/{restriction_id}/lift", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def lift_user_restriction(
    restriction_id: uuid.UUID,
    body: LiftRestrictionRequest,
    request: Request,
    admin_user: User = Depends(require_role(UserRole.moderator, UserRole.admin)),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    restriction = await db.get(UserRestriction, restriction_id)
    if restriction is None:
        from app.core.exceptions import AppError
        from app.core.responses import ErrorCode

        raise AppError(ErrorCode.NOT_FOUND, "Restriction not found")

    if restriction.lifted_at is None:
        restriction.lifted_at = datetime.now(timezone.utc)
        restriction.lifted_by_user_id = admin_user.id
        if body.notes:
            restriction.notes = f"{restriction.notes or ''}\nLift note: {body.notes}".strip()
        db.add(
            AuditLog(
                id=uuid.uuid4(),
                actor_id=admin_user.id,
                action="user_restriction.lifted",
                resource_type="user_restriction",
                resource_id=str(restriction.id),
                payload={"user_id": str(restriction.user_id), "notes": body.notes},
            )
        )
        await db.commit()
        await db.refresh(restriction)

    return ApiResponse(data=_restriction_out(restriction))


@router.get("", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def dashboard(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    return ApiResponse(data=await get_dashboard(db, user_id=user.id))
