import uuid
from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.core.exceptions import AppError
from app.core.responses import ApiResponse, ErrorCode
from app.db.session import get_db
from app.models.contribution import Contribution, ContributionStatus
from app.models.events import FeedbackEvent, AuditLog
from app.models.user import User

router = APIRouter(prefix="/contributions", tags=["feedback"])

VALID_VOTES = {"useful", "not_useful"}


class FeedbackRequest(BaseModel):
    vote: str
    reason: str | None = None
    correction: str | None = None


class FeedbackOut(BaseModel):
    feedback_id: str
    accepted: bool
    vote: str


@router.post("/{contribution_id}/feedback", status_code=201, response_model=ApiResponse[FeedbackOut])
async def submit_feedback(
    contribution_id: uuid.UUID,
    body: FeedbackRequest,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if body.vote not in VALID_VOTES:
        raise AppError(ErrorCode.VALIDATION_ERROR, f"vote must be one of {VALID_VOTES}")

    contribution: Contribution | None = await db.get(Contribution, contribution_id)
    if not contribution or contribution.status != ContributionStatus.published:
        raise AppError(ErrorCode.NOT_FOUND, "Published contribution not found")

    # Idempotency
    if idempotency_key:
        existing = (
            await db.execute(
                select(FeedbackEvent).where(
                    FeedbackEvent.idempotency_key == idempotency_key,
                    FeedbackEvent.user_id == user.id,
                    FeedbackEvent.contribution_id == contribution_id,
                )
            )
        ).scalar_one_or_none()
        if existing:
            return ApiResponse(data=FeedbackOut(feedback_id=str(existing.id), accepted=True, vote=existing.vote))

        reused = (
            await db.execute(select(FeedbackEvent).where(FeedbackEvent.idempotency_key == idempotency_key))
        ).scalar_one_or_none()
        if reused:
            raise AppError(ErrorCode.CONFLICT, "Idempotency key already used")

    existing_vote = (
        await db.execute(
            select(FeedbackEvent).where(
                FeedbackEvent.contribution_id == contribution_id,
                FeedbackEvent.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if existing_vote:
        raise AppError(ErrorCode.CONFLICT, "Feedback already submitted for this contribution")

    useful_count = (
        await db.execute(
            select(func.count()).where(
                FeedbackEvent.contribution_id == contribution_id,
                FeedbackEvent.vote == "useful",
            )
        )
    ).scalar_one()
    total_count = (
        await db.execute(select(func.count()).where(FeedbackEvent.contribution_id == contribution_id))
    ).scalar_one()

    event = FeedbackEvent(
        id=uuid.uuid4(),
        contribution_id=contribution_id,
        user_id=user.id,
        vote=body.vote,
        reason=body.reason,
        correction=body.correction,
        idempotency_key=idempotency_key,
    )
    db.add(event)

    new_total = total_count + 1
    new_useful = useful_count + (1 if body.vote == "useful" else 0)
    contribution.quality_score = round(new_useful / new_total, 3)

    # Update author trust_score (simple nudge)
    from app.models.user import User as UserModel
    delta = 0.01 if body.vote == "useful" else -0.005
    author = await db.get(UserModel, contribution.author_id)
    if author:
        author.trust_score = max(0.0, min(1.0, author.trust_score + delta))

    # Analytics event in audit_log
    db.add(AuditLog(
        id=uuid.uuid4(),
        actor_id=user.id,
        action="feedback.submitted",
        resource_type="contribution",
        resource_id=str(contribution_id),
        payload={"vote": body.vote, "has_correction": bool(body.correction)},
    ))

    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        message = str(exc.orig)
        if "uq_feedback_events_contribution_user" in message:
            raise AppError(ErrorCode.CONFLICT, "Feedback already submitted for this contribution")
        if "feedback_events_idempotency_key" in message:
            raise AppError(ErrorCode.CONFLICT, "Idempotency key already used")
        raise

    return ApiResponse(data=FeedbackOut(feedback_id=str(event.id), accepted=True, vote=body.vote))
