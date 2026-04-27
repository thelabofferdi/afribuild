"""Personal dashboard — synthesised stats for a user."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.contribution import Contribution, ContributionStatus
from app.models.gamification import UserBadge, UserXpProfile, XpTransaction
from app.models.notifications import UserNotification


async def get_dashboard(
    db: AsyncSession, *, user_id: uuid.UUID
) -> dict[str, Any]:
    """Build the personal dashboard payload."""
    now = datetime.now(timezone.utc)
    week_ago = now - timedelta(days=7)

    # ── Contributions ────────────────────────────────────────────────
    total_contributions = (
        await db.execute(
            select(func.count(Contribution.id)).where(
                Contribution.author_id == user_id,
                Contribution.status == ContributionStatus.published,
            )
        )
    ).scalar_one()

    recent_contributions = (
        await db.execute(
            select(func.count(Contribution.id)).where(
                Contribution.author_id == user_id,
                Contribution.status == ContributionStatus.published,
                Contribution.published_at >= week_ago,
            )
        )
    ).scalar_one()

    category_rows = (
        await db.execute(
            select(Contribution.category, func.count(Contribution.id))
            .where(
                Contribution.author_id == user_id,
                Contribution.status == ContributionStatus.published,
            )
            .group_by(Contribution.category)
            .order_by(func.count(Contribution.id).desc())
        )
    ).all()
    categories = [
        {"category": cat, "count": int(cnt)} for cat, cnt in category_rows
    ]

    # ── XP / Gamification ────────────────────────────────────────────
    xp_profile = await db.get(UserXpProfile, user_id)
    xp_data: dict[str, Any]
    if xp_profile:
        xp_data = {
            "total_xp": xp_profile.total_xp,
            "level": xp_profile.level,
            "current_streak": xp_profile.current_streak,
            "longest_streak": xp_profile.longest_streak,
        }
    else:
        xp_data = {
            "total_xp": 0,
            "level": 1,
            "current_streak": 0,
            "longest_streak": 0,
        }

    # ── Leaderboard rank ─────────────────────────────────────────────
    if xp_profile:
        rank = (
            await db.execute(
                select(func.count(UserXpProfile.user_id)).where(
                    UserXpProfile.total_xp > xp_profile.total_xp
                )
            )
        ).scalar_one()
        leaderboard_rank = int(rank) + 1
    else:
        leaderboard_rank = 0

    # ── Recent badges ────────────────────────────────────────────────
    badge_rows = (
        await db.execute(
            select(UserBadge)
            .where(UserBadge.user_id == user_id)
            .order_by(UserBadge.earned_at.desc())
            .limit(5)
        )
    ).scalars().all()
    recent_badges = [
        {
            "badge_id": str(b.badge_id),
            "earned_at": b.earned_at.isoformat(),
        }
        for b in badge_rows
    ]

    # ── Weekly XP activity (last 7 days) ─────────────────────────────
    xp_daily = (
        await db.execute(
            select(
                func.date_trunc("day", XpTransaction.created_at).label("day"),
                func.sum(XpTransaction.amount).label("xp"),
            )
            .where(
                XpTransaction.user_id == user_id,
                XpTransaction.created_at >= week_ago,
            )
            .group_by("day")
            .order_by("day")
        )
    ).all()
    activity = [
        {"day": d.isoformat() if hasattr(d, "isoformat") else str(d), "xp": int(xp)}
        for d, xp in xp_daily
    ]

    # ── Unread notifications ─────────────────────────────────────────
    unread_count = (
        await db.execute(
            select(func.count(UserNotification.id)).where(
                UserNotification.user_id == user_id,
                UserNotification.is_read.is_(False),
            )
        )
    ).scalar_one()

    return {
        "contributions": {
            "total": int(total_contributions),
            "this_week": int(recent_contributions),
            "categories": categories,
        },
        "xp": xp_data,
        "leaderboard_rank": leaderboard_rank,
        "recent_badges": recent_badges,
        "activity": activity,
        "unread_notifications": int(unread_count),
    }
