import uuid

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.core.limiter import limiter
from app.core.responses import ApiResponse
from app.db.session import get_db
from app.models.user import User
from app.services.community_verification_service import (
    cast_vote,
    get_contributions_needing_verification,
    get_verification_status,
)

router = APIRouter(prefix="/verification", tags=["verification"])


class CastVoteRequest(BaseModel):
    contribution_id: str
    vote: str  # confirm | deny
    comment: str | None = None


@router.post("/vote", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def vote_on_contribution(
    request: Request,
    body: CastVoteRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    result = await cast_vote(
        db,
        contribution_id=uuid.UUID(body.contribution_id),
        voter_id=user.id,
        vote=body.vote,
        comment=body.comment,
    )
    await db.commit()
    return ApiResponse(data=result)


@router.get("/status/{contribution_id}", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def verification_status(
    contribution_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    status = await get_verification_status(db, contribution_id)
    return ApiResponse(data=status)


@router.get("/queue", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def verification_queue(
    request: Request,
    limit: int = Query(20, ge=1, le=50),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    items = await get_contributions_needing_verification(
        db, limit=limit, exclude_voter_id=user.id
    )
    return ApiResponse(data={"items": items, "meta": {"count": len(items)}})
