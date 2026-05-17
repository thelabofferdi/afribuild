from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.core.responses import ErrorCode
from app.db.session import AsyncSessionLocal
from app.core.config import settings
from app.models.contribution import Contribution, ContributionStatus
from app.models.events import AuditLog
from app.models.restrictions import UserRestriction
from app.models.user import User
from app.services.spatial_math import haversine_m


DUPLICATE_LOOKBACK_HOURS = 2
DUPLICATE_RADIUS_M = 100.0
DUPLICATE_TEXT_SIMILARITY = 0.75
DUPLICATE_SPAM_RISK = 0.7
HIGH_SPAM_RISK_REVIEW_THRESHOLD = 0.7
LOW_AUTHOR_TRUST_REVIEW_THRESHOLD = 0.3
SUSPICIOUS_AUTHOR_COOLDOWN_LOOKBACK_HOURS = 1
SUSPICIOUS_AUTHOR_COOLDOWN_THRESHOLD = 3
PERSISTENT_RESTRICTION_LOOKBACK_HOURS = 24
PERSISTENT_RESTRICTION_COOLDOWN_THRESHOLD = 2
PERSISTENT_RESTRICTION_DURATION_HOURS = 24


def public_contribution_cutoff() -> datetime:
    return datetime.now(timezone.utc) - timedelta(hours=settings.CONTRIBUTION_PUBLIC_TTL_HOURS)


def is_public_contribution_fresh(contribution: Contribution) -> bool:
    if contribution.status != ContributionStatus.published or contribution.published_at is None:
        return False
    published_at = contribution.published_at
    if published_at.tzinfo is None:
        published_at = published_at.replace(tzinfo=timezone.utc)
    return published_at.astimezone(timezone.utc) >= public_contribution_cutoff()


def requires_human_review(contribution: Contribution, *, author_trust_score: float | None = None) -> bool:
    if float(contribution.spam_risk or 0.0) >= HIGH_SPAM_RISK_REVIEW_THRESHOLD:
        return True
    if author_trust_score is not None and float(author_trust_score) < LOW_AUTHOR_TRUST_REVIEW_THRESHOLD:
        return True
    return False


async def enforce_suspicious_author_cooldown(db: AsyncSession, author: User) -> None:
    if float(author.trust_score or 0.0) >= LOW_AUTHOR_TRUST_REVIEW_THRESHOLD:
        return

    active_restriction = await _get_active_restriction(db, author)
    if active_restriction is not None:
        raise AppError(
            ErrorCode.RATE_LIMITED,
            "Author temporarily restricted after repeated suspicious reports",
        )

    recent_cooldowns = await _recent_cooldown_count(db, author)
    if recent_cooldowns >= PERSISTENT_RESTRICTION_COOLDOWN_THRESHOLD:
        await _create_persistent_restriction(author=author, cooldown_count=recent_cooldowns)
        raise AppError(
            ErrorCode.RATE_LIMITED,
            "Author temporarily restricted after repeated suspicious reports",
        )

    cutoff = datetime.now(timezone.utc) - timedelta(hours=SUSPICIOUS_AUTHOR_COOLDOWN_LOOKBACK_HOURS)
    suspicious_count = (
        await db.execute(
            select(func.count(Contribution.id)).where(
                Contribution.author_id == author.id,
                Contribution.created_at >= cutoff,
                or_(
                    Contribution.spam_risk >= HIGH_SPAM_RISK_REVIEW_THRESHOLD,
                    Contribution.status == ContributionStatus.human_review,
                ),
            )
        )
    ).scalar_one()

    if int(suspicious_count or 0) >= SUSPICIOUS_AUTHOR_COOLDOWN_THRESHOLD:
        await _write_cooldown_audit(author=author, suspicious_count=int(suspicious_count or 0))
        raise AppError(
            ErrorCode.RATE_LIMITED,
            "Too many recent suspicious reports, retry later",
        )


async def _get_active_restriction(db: AsyncSession, author: User) -> UserRestriction | None:
    now = datetime.now(timezone.utc)
    return (
        await db.execute(
            select(UserRestriction).where(
                UserRestriction.user_id == author.id,
                UserRestriction.lifted_at.is_(None),
                UserRestriction.expires_at > now,
            )
        )
    ).scalars().first()


async def _recent_cooldown_count(db: AsyncSession, author: User) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=PERSISTENT_RESTRICTION_LOOKBACK_HOURS)
    return int(
        (
            await db.execute(
                select(func.count(AuditLog.id)).where(
                    AuditLog.actor_id == author.id,
                    AuditLog.action == "contribution.cooldown.rate_limited",
                    AuditLog.created_at >= cutoff,
                )
            )
        ).scalar_one()
        or 0
    )


async def _write_cooldown_audit(*, author: User, suspicious_count: int) -> None:
    async with AsyncSessionLocal() as audit_db:
        audit_db.add(
            AuditLog(
                id=uuid.uuid4(),
                actor_id=author.id,
                action="contribution.cooldown.rate_limited",
                resource_type="user",
                resource_id=str(author.id),
                payload={
                    "trust_score": float(author.trust_score or 0.0),
                    "suspicious_count": suspicious_count,
                    "threshold": SUSPICIOUS_AUTHOR_COOLDOWN_THRESHOLD,
                    "lookback_hours": SUSPICIOUS_AUTHOR_COOLDOWN_LOOKBACK_HOURS,
                },
            )
        )
        await audit_db.commit()


async def _create_persistent_restriction(*, author: User, cooldown_count: int) -> None:
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(hours=PERSISTENT_RESTRICTION_DURATION_HOURS)
    async with AsyncSessionLocal() as audit_db:
        audit_db.add(
            UserRestriction(
                id=uuid.uuid4(),
                user_id=author.id,
                reason_code="repeated_suspicious_reports",
                source="contribution_quality_service",
                notes="Automatic temporary restriction after repeated cooldowns",
                starts_at=now,
                expires_at=expires_at,
            )
        )
        audit_db.add(
            AuditLog(
                id=uuid.uuid4(),
                actor_id=author.id,
                action="contribution.restriction.rate_limited",
                resource_type="user",
                resource_id=str(author.id),
                payload={
                    "trust_score": float(author.trust_score or 0.0),
                    "cooldown_count": cooldown_count,
                    "threshold": PERSISTENT_RESTRICTION_COOLDOWN_THRESHOLD,
                    "lookback_hours": PERSISTENT_RESTRICTION_LOOKBACK_HOURS,
                    "duration_hours": PERSISTENT_RESTRICTION_DURATION_HOURS,
                },
            )
        )
        await audit_db.commit()


def _tokens(value: str) -> set[str]:
    normalized = "".join(char.lower() if char.isalnum() else " " for char in value)
    return {token for token in normalized.split() if len(token) >= 3}


def _text_similarity(left: str, right: str) -> float:
    left_tokens = _tokens(left)
    right_tokens = _tokens(right)
    if not left_tokens or not right_tokens:
        return 0.0
    return len(left_tokens & right_tokens) / len(left_tokens | right_tokens)


async def apply_initial_duplicate_risk(
    db: AsyncSession,
    contribution: Contribution,
) -> dict[str, Any] | None:
    if contribution.lat is None or contribution.lng is None:
        return None

    cutoff = datetime.now(timezone.utc) - timedelta(hours=DUPLICATE_LOOKBACK_HOURS)
    stmt = (
        select(Contribution)
        .where(Contribution.category == contribution.category)
        .where(Contribution.status != ContributionStatus.rejected)
        .where(Contribution.lat.is_not(None))
        .where(Contribution.lng.is_not(None))
        .where(Contribution.created_at >= cutoff)
        .order_by(Contribution.created_at.desc())
        .limit(100)
    )
    candidates = (await db.execute(stmt)).scalars().all()

    source_text = f"{contribution.title} {contribution.body} {contribution.category}"
    for candidate in candidates:
        distance_m = haversine_m(
            float(contribution.lat),
            float(contribution.lng),
            float(candidate.lat),
            float(candidate.lng),
        )
        if distance_m > DUPLICATE_RADIUS_M:
            continue

        candidate_text = f"{candidate.title} {candidate.body} {candidate.category}"
        similarity = _text_similarity(source_text, candidate_text)
        if similarity < DUPLICATE_TEXT_SIMILARITY:
            continue

        contribution.spam_risk = max(float(contribution.spam_risk or 0.0), DUPLICATE_SPAM_RISK)
        return {
            "duplicate_suspected": True,
            "matched_contribution_id": str(candidate.id),
            "distance_m": round(distance_m, 3),
            "text_similarity": round(similarity, 3),
            "spam_risk": contribution.spam_risk,
        }

    return None
