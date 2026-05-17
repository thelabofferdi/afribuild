import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.db.session import get_db
from app.models.contribution import Contribution, ContributionStatus
from app.models.events import ModerationRecord, ModerationDecision, AuditLog
from app.models.user import User, UserRole
from app.core.deps import require_role
from app.core.exceptions import AppError
from app.core.responses import ErrorCode, ApiResponse
from app.services.alerts_service import create_alert_for_contribution
from app.services.contribution_quality_service import HIGH_SPAM_RISK_REVIEW_THRESHOLD
from pydantic import BaseModel

router = APIRouter(prefix="/moderation", tags=["moderation"])


class DecisionRequest(BaseModel):
    contribution_id: str
    decision: ModerationDecision
    reason_code: str
    notes: str | None = None


class DecisionOut(BaseModel):
    id: str
    contribution_id: str
    decision: str
    reason_code: str
    decided_at: str


class QueueItem(BaseModel):
    contribution_id: str
    title: str
    category: str
    status: str
    submitted_at: str
    spam_risk: float | None = None
    priority: dict


MODERATION_REVIEW_STATUSES = {
    ContributionStatus.submitted,
    ContributionStatus.human_review,
}


def _queue_priority(contribution: Contribution) -> dict:
    score = 0.0
    reasons: list[str] = []
    if contribution.status == ContributionStatus.human_review:
        score += 100.0
        reasons.append("human_review")
    if float(contribution.spam_risk or 0.0) >= HIGH_SPAM_RISK_REVIEW_THRESHOLD:
        score += 60.0
        reasons.append("high_spam_risk")
    return {"score": round(score, 3), "reasons": reasons}


@router.get("/queue", response_model=ApiResponse[dict])
async def get_queue(
    category: str | None = Query(None),
    limit: int = Query(50, le=200),
    cursor: str | None = Query(None),
    moderator: User = Depends(require_role(UserRole.moderator, UserRole.admin)),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(Contribution)
        .where(Contribution.status.in_([status.value for status in MODERATION_REVIEW_STATUSES]))
        .order_by(Contribution.created_at)
        .limit(max(limit * 4, limit))
    )
    if category:
        stmt = stmt.where(Contribution.category == category)
    if cursor:
        stmt = stmt.where(Contribution.id > uuid.UUID(cursor))

    rows = (await db.execute(stmt)).scalars().all()
    rows = sorted(
        rows,
        key=lambda row: (-float(_queue_priority(row)["score"]), row.created_at, row.id),
    )[:limit]
    items = [
        QueueItem(
            contribution_id=str(r.id),
            title=r.title,
            category=r.category,
            status=r.status.value,
            submitted_at=r.updated_at.isoformat(),
            spam_risk=r.spam_risk,
            priority=_queue_priority(r),
        ).model_dump()
        for r in rows
    ]
    next_cursor = str(rows[-1].id) if len(rows) == limit else None
    return ApiResponse(data={"items": items, "next_cursor": next_cursor})


@router.post("/decisions", response_model=ApiResponse[DecisionOut])
async def create_decision(
    body: DecisionRequest,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    moderator: User = Depends(require_role(UserRole.moderator, UserRole.admin)),
    db: AsyncSession = Depends(get_db),
):
    # Idempotency
    if idempotency_key:
        existing = (await db.execute(
            select(ModerationRecord).where(ModerationRecord.idempotency_key == idempotency_key)
        )).scalar_one_or_none()
        if existing:
            return ApiResponse(data=_decision_out(existing))

    contribution: Contribution | None = await db.get(Contribution, uuid.UUID(body.contribution_id))
    if not contribution:
        raise AppError(ErrorCode.NOT_FOUND, "Contribution not found")

    # Apply decision
    if body.decision == ModerationDecision.approve:
        contribution.status = ContributionStatus.published
        contribution.published_at = datetime.now(timezone.utc)
    elif body.decision == ModerationDecision.reject:
        contribution.status = ContributionStatus.rejected
    # escalate keeps current status

    record = ModerationRecord(
        id=uuid.uuid4(),
        contribution_id=contribution.id,
        moderator_id=moderator.id,
        decision=body.decision,
        reason_code=body.reason_code,
        notes=body.notes,
        idempotency_key=idempotency_key,
    )
    db.add(record)

    # Audit log
    db.add(AuditLog(
        id=uuid.uuid4(),
        actor_id=moderator.id,
        action="moderation.decision",
        resource_type="contribution",
        resource_id=str(contribution.id),
        payload={"decision": body.decision.value, "reason_code": body.reason_code},
    ))

    if body.decision in (ModerationDecision.approve, ModerationDecision.reject):
        decision_payload = {
            "decision": body.decision.value,
            "reason_code": body.reason_code,
        }
        await create_alert_for_contribution(
            db,
            contribution,
            source="moderation.decision",
            payload=decision_payload,
            severity="high" if body.decision == ModerationDecision.reject else "info",
        )
        if body.decision == ModerationDecision.approve:
            await create_alert_for_contribution(
                db,
                contribution,
                source="contribution.published",
                payload={"status": ContributionStatus.published.value},
                severity="info",
            )

    await db.commit()
    await db.refresh(record)
    return ApiResponse(data=_decision_out(record))


def _decision_out(r: ModerationRecord) -> DecisionOut:
    return DecisionOut(
        id=str(r.id),
        contribution_id=str(r.contribution_id),
        decision=r.decision.value,
        reason_code=r.reason_code,
        decided_at=r.decided_at.isoformat(),
    )
