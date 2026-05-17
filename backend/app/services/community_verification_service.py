from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.core.responses import ErrorCode
from app.models.contribution import Contribution, ContributionStatus
from app.models.user import User
from app.models.verification import CommunityVote, VerificationSummary
from app.services.contribution_quality_service import is_public_contribution_fresh, public_contribution_cutoff
from app.services.gamification_service import XP_REWARDS, award_xp

AUTO_PUBLISH_WEIGHTED_THRESHOLD = 3.0
AUTO_PUBLISH_MIN_CONFIRMS = 3
TRUST_SCORE_CONFIRM_BONUS = 0.02
TRUST_SCORE_DENY_PENALTY = 0.01
TRUST_SCORE_GOOD_VOTE_BONUS = 0.005
VERIFICATION_QUEUE_FETCH_LIMIT = 500
MIN_TRUST_SCORE = 0.0
MAX_TRUST_SCORE = 1.0

VERIFIABLE_STATUSES = {
    ContributionStatus.submitted,
    ContributionStatus.auto_screened,
    ContributionStatus.human_review,
    ContributionStatus.ai_enriched,
}


def _clamp_trust(score: float) -> float:
    return max(MIN_TRUST_SCORE, min(MAX_TRUST_SCORE, score))


async def cast_vote(
    db: AsyncSession,
    *,
    contribution_id: uuid.UUID,
    voter_id: uuid.UUID,
    vote: str,
    comment: str | None = None,
) -> dict[str, Any]:
    if vote not in ("confirm", "deny"):
        raise AppError(ErrorCode.VALIDATION_ERROR, "vote must be 'confirm' or 'deny'")

    contribution = await db.get(Contribution, contribution_id)
    if contribution is None:
        raise AppError(ErrorCode.NOT_FOUND, "Contribution not found")

    if contribution.status not in VERIFIABLE_STATUSES and contribution.status != ContributionStatus.published:
        raise AppError(ErrorCode.CONFLICT, "Contribution is not in a verifiable state")

    if contribution.author_id == voter_id:
        raise AppError(ErrorCode.FORBIDDEN, "Cannot vote on your own contribution")

    existing = (
        await db.execute(
            select(CommunityVote).where(
                CommunityVote.contribution_id == contribution_id,
                CommunityVote.voter_id == voter_id,
            )
        )
    ).scalar_one_or_none()

    if existing is not None:
        raise AppError(ErrorCode.CONFLICT, "You have already voted on this contribution")

    voter = await db.get(User, voter_id)
    voter_trust = voter.trust_score if voter else 0.5

    community_vote = CommunityVote(
        id=uuid.uuid4(),
        contribution_id=contribution_id,
        voter_id=voter_id,
        vote=vote,
        comment=comment,
        voter_trust_score=voter_trust,
    )
    db.add(community_vote)

    summary = await db.get(VerificationSummary, contribution_id)
    if summary is None:
        summary = VerificationSummary(
            contribution_id=contribution_id,
            confirm_count=0,
            deny_count=0,
            weighted_score=0.0,
            auto_published=False,
        )
        db.add(summary)

    if vote == "confirm":
        summary.confirm_count = (summary.confirm_count or 0) + 1
    else:
        summary.deny_count = (summary.deny_count or 0) + 1

    summary.weighted_score = await _compute_weighted_score(db, contribution_id)
    _apply_contribution_quality_scores(contribution, summary)
    await _apply_author_trust_score(db, contribution, vote)

    xp_result = await award_xp(
        db,
        user_id=voter_id,
        amount=XP_REWARDS["verification_vote"],
        reason="verification_vote",
        resource_type="contribution",
        resource_id=str(contribution_id),
    )

    auto_published = False
    revalidated = False
    if (
        summary.weighted_score >= AUTO_PUBLISH_WEIGHTED_THRESHOLD
        and summary.confirm_count >= AUTO_PUBLISH_MIN_CONFIRMS
        and contribution.status in VERIFIABLE_STATUSES
        and not summary.auto_published
    ):
        contribution.status = ContributionStatus.published
        contribution.published_at = datetime.now(timezone.utc)
        summary.auto_published = True
        summary.auto_published_at = datetime.now(timezone.utc)
        auto_published = True

        if contribution.author_id:
            await award_xp(
                db,
                user_id=contribution.author_id,
                amount=XP_REWARDS["verification_confirmed_by_community"],
                reason="contribution_community_verified",
                resource_type="contribution",
                resource_id=str(contribution_id),
            )

        await _reward_confirming_voters(db, contribution_id)

    if vote == "confirm" and contribution.status == ContributionStatus.published and not is_public_contribution_fresh(contribution):
        contribution.published_at = datetime.now(timezone.utc)
        revalidated = True

    await db.flush()

    return {
        "vote": vote,
        "contribution_id": str(contribution_id),
        "verification": {
            "confirm_count": summary.confirm_count,
            "deny_count": summary.deny_count,
            "weighted_score": round(summary.weighted_score, 3),
            "quality_score": contribution.quality_score,
            "spam_risk": contribution.spam_risk,
            "auto_published": auto_published,
            "revalidated": revalidated,
        },
        "xp": xp_result,
    }


async def _compute_weighted_score(
    db: AsyncSession, contribution_id: uuid.UUID
) -> float:
    votes = (
        await db.execute(
            select(CommunityVote).where(
                CommunityVote.contribution_id == contribution_id
            )
        )
    ).scalars().all()

    score = 0.0
    for v in votes:
        weight = max(0.1, v.voter_trust_score)
        if v.vote == "confirm":
            score += weight
        else:
            score -= weight * 0.5
    return score


def _apply_contribution_quality_scores(
    contribution: Contribution,
    summary: VerificationSummary,
) -> None:
    total_votes = int(summary.confirm_count or 0) + int(summary.deny_count or 0)
    if total_votes <= 0:
        return

    contribution.quality_score = round(float(summary.confirm_count or 0) / total_votes, 3)
    contribution.spam_risk = round(float(summary.deny_count or 0) / total_votes, 3)


async def _apply_author_trust_score(
    db: AsyncSession,
    contribution: Contribution,
    vote: str,
) -> None:
    author = await db.get(User, contribution.author_id)
    if author is None:
        return

    delta = TRUST_SCORE_CONFIRM_BONUS if vote == "confirm" else -TRUST_SCORE_DENY_PENALTY
    author.trust_score = round(_clamp_trust(float(author.trust_score or 0.0) + delta), 3)


async def _reward_confirming_voters(
    db: AsyncSession, contribution_id: uuid.UUID
) -> None:
    confirming_votes = (
        await db.execute(
            select(CommunityVote).where(
                CommunityVote.contribution_id == contribution_id,
                CommunityVote.vote == "confirm",
            )
        )
    ).scalars().all()

    for v in confirming_votes:
        voter = await db.get(User, v.voter_id)
        if voter:
            voter.trust_score = _clamp_trust(voter.trust_score + TRUST_SCORE_GOOD_VOTE_BONUS)


async def get_verification_status(
    db: AsyncSession, contribution_id: uuid.UUID
) -> dict[str, Any]:
    contribution = await db.get(Contribution, contribution_id)
    if contribution is None:
        raise AppError(ErrorCode.NOT_FOUND, "Contribution not found")

    summary = await db.get(VerificationSummary, contribution_id)

    votes = (
        await db.execute(
            select(CommunityVote)
            .where(CommunityVote.contribution_id == contribution_id)
            .order_by(CommunityVote.created_at.desc())
        )
    ).scalars().all()

    return {
        "contribution_id": str(contribution_id),
        "contribution_status": contribution.status.value,
        "confirm_count": summary.confirm_count if summary else 0,
        "deny_count": summary.deny_count if summary else 0,
        "weighted_score": round(summary.weighted_score, 3) if summary else 0.0,
        "quality_score": contribution.quality_score,
        "spam_risk": contribution.spam_risk,
        "auto_published": summary.auto_published if summary else False,
        "threshold_to_publish": AUTO_PUBLISH_WEIGHTED_THRESHOLD,
        "min_confirms_to_publish": AUTO_PUBLISH_MIN_CONFIRMS,
        "votes": [
            {
                "id": str(v.id),
                "voter_id": str(v.voter_id),
                "vote": v.vote,
                "comment": v.comment,
                "created_at": v.created_at.isoformat(),
            }
            for v in votes
        ],
    }


async def get_contributions_needing_verification(
    db: AsyncSession,
    *,
    limit: int = 20,
    exclude_voter_id: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    stmt = (
        select(Contribution)
        .where(
            or_(
                Contribution.status.in_([s.value for s in VERIFIABLE_STATUSES]),
                and_(
                    Contribution.status == ContributionStatus.published,
                    Contribution.published_at.is_not(None),
                    Contribution.published_at < public_contribution_cutoff(),
                ),
            )
        )
        .order_by(Contribution.created_at.desc())
        .limit(max(VERIFICATION_QUEUE_FETCH_LIMIT, limit * 10))
    )
    contributions = (await db.execute(stmt)).scalars().all()

    result = []
    for c in contributions:
        if exclude_voter_id and c.author_id == exclude_voter_id:
            continue

        if exclude_voter_id:
            already_voted = (
                await db.execute(
                    select(CommunityVote.id).where(
                        CommunityVote.contribution_id == c.id,
                        CommunityVote.voter_id == exclude_voter_id,
                    )
                )
            ).scalar_one_or_none()
            if already_voted:
                continue

        summary = await db.get(VerificationSummary, c.id)
        priority = _verification_queue_priority(c, summary)
        result.append({
            "id": str(c.id),
            "title": c.title,
            "body": c.body,
            "category": c.category,
            "lat": c.lat,
            "lng": c.lng,
            "status": c.status.value,
            "created_at": c.created_at.isoformat(),
            "verification": {
                "confirm_count": summary.confirm_count if summary else 0,
                "deny_count": summary.deny_count if summary else 0,
                "weighted_score": round(summary.weighted_score, 3) if summary else 0.0,
                "quality_score": c.quality_score,
                "spam_risk": c.spam_risk,
            },
            "priority": priority,
        })

    result.sort(
        key=lambda item: (
            -float(item["priority"]["score"]),
            str(item["created_at"]),
            str(item["id"]),
        )
    )
    return result[:limit]


def _verification_queue_priority(
    contribution: Contribution,
    summary: VerificationSummary | None,
) -> dict[str, Any]:
    score = 0.0
    reasons: list[str] = []

    if contribution.status == ContributionStatus.published and not is_public_contribution_fresh(contribution):
        score += 100.0
        reasons.append("public_visibility_expired")

    if float(contribution.spam_risk or 0.0) >= 0.7:
        score += 60.0
        reasons.append("high_spam_risk")

    if summary is None or (int(summary.confirm_count or 0) + int(summary.deny_count or 0)) == 0:
        score += 20.0
        reasons.append("no_community_votes")

    return {"score": round(score, 3), "reasons": reasons}
