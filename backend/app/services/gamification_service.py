from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.gamification import (
    BadgeDefinition,
    CommunityMission,
    UserBadge,
    UserMissionProgress,
    UserXpProfile,
    XpTransaction,
)

LEVEL_THRESHOLDS: list[tuple[int, int, str]] = [
    (1, 0, "Explorateur"),
    (2, 200, "Contributeur"),
    (3, 600, "Cartographe"),
    (4, 1500, "Expert"),
    (5, 4000, "Ambassadeur"),
]

XP_REWARDS: dict[str, int] = {
    "contribution_published": 25,
    "contribution_voice": 35,
    "contribution_photo": 40,
    "verification_vote": 10,
    "verification_confirmed_by_community": 15,
    "streak_daily": 5,
    "mission_completed": 50,
}


def _compute_level(total_xp: int) -> tuple[int, str]:
    level = 1
    name = "Explorateur"
    for lvl, threshold, lvl_name in LEVEL_THRESHOLDS:
        if total_xp >= threshold:
            level = lvl
            name = lvl_name
    return level, name


def _next_level_xp(current_level: int) -> int | None:
    for lvl, threshold, _ in LEVEL_THRESHOLDS:
        if lvl == current_level + 1:
            return threshold
    return None


async def get_or_create_xp_profile(
    db: AsyncSession, user_id: uuid.UUID
) -> UserXpProfile:
    profile = await db.get(UserXpProfile, user_id)
    if profile is not None:
        return profile

    profile = UserXpProfile(user_id=user_id)
    db.add(profile)
    await db.flush()
    return profile


async def award_xp(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    amount: int,
    reason: str,
    resource_type: str | None = None,
    resource_id: str | None = None,
) -> dict[str, Any]:
    profile = await get_or_create_xp_profile(db, user_id)

    old_level = profile.level
    profile.total_xp += amount

    new_level, level_name = _compute_level(profile.total_xp)
    profile.level = new_level
    profile.level_name = level_name

    now = datetime.now(timezone.utc)
    today = now.date()

    if profile.last_activity_date is not None:
        last_date = profile.last_activity_date.date()
        if today == last_date + timedelta(days=1):
            profile.current_streak_days += 1
        elif today > last_date + timedelta(days=1):
            profile.current_streak_days = 1
    else:
        profile.current_streak_days = 1

    if profile.current_streak_days > profile.longest_streak_days:
        profile.longest_streak_days = profile.current_streak_days

    profile.last_activity_date = now

    if reason.startswith("contribution"):
        profile.contributions_count += 1
    elif reason.startswith("verification"):
        profile.verifications_count += 1

    tx = XpTransaction(
        id=uuid.uuid4(),
        user_id=user_id,
        amount=amount,
        reason=reason,
        resource_type=resource_type,
        resource_id=resource_id,
    )
    db.add(tx)

    leveled_up = new_level > old_level
    newly_earned = await _check_and_award_badges(db, profile)

    await db.flush()

    return {
        "xp_gained": amount,
        "total_xp": profile.total_xp,
        "level": profile.level,
        "level_name": profile.level_name,
        "leveled_up": leveled_up,
        "streak_days": profile.current_streak_days,
        "new_badges": newly_earned,
    }


async def _check_and_award_badges(
    db: AsyncSession, profile: UserXpProfile
) -> list[dict[str, Any]]:
    existing_ids = set(
        row[0]
        for row in (
            await db.execute(
                select(UserBadge.badge_id).where(UserBadge.user_id == profile.user_id)
            )
        ).all()
    )

    all_badges = (
        await db.execute(
            select(BadgeDefinition).where(BadgeDefinition.is_active.is_(True))
        )
    ).scalars().all()

    newly_earned: list[dict[str, Any]] = []
    for badge in all_badges:
        if badge.id in existing_ids:
            continue
        if _badge_criteria_met(badge, profile):
            user_badge = UserBadge(
                id=uuid.uuid4(),
                user_id=profile.user_id,
                badge_id=badge.id,
            )
            db.add(user_badge)
            profile.total_xp += badge.xp_reward

            tx = XpTransaction(
                id=uuid.uuid4(),
                user_id=profile.user_id,
                amount=badge.xp_reward,
                reason="badge_earned",
                resource_type="badge",
                resource_id=badge.id,
            )
            db.add(tx)

            newly_earned.append({
                "badge_id": badge.id,
                "name": badge.name,
                "description": badge.description,
                "icon": badge.icon,
                "xp_reward": badge.xp_reward,
            })

    return newly_earned


def _badge_criteria_met(badge: BadgeDefinition, profile: UserXpProfile) -> bool:
    criteria = badge.criteria or {}

    if "contributions_count" in criteria:
        if profile.contributions_count < criteria["contributions_count"]:
            return False

    if "verifications_count" in criteria:
        if profile.verifications_count < criteria["verifications_count"]:
            return False

    if "streak_days" in criteria:
        if profile.current_streak_days < criteria["streak_days"]:
            return False

    if "level" in criteria:
        if profile.level < criteria["level"]:
            return False

    return True


async def get_user_profile(
    db: AsyncSession, user_id: uuid.UUID
) -> dict[str, Any]:
    profile = await get_or_create_xp_profile(db, user_id)
    next_xp = _next_level_xp(profile.level)

    badges = (
        await db.execute(
            select(UserBadge, BadgeDefinition)
            .join(BadgeDefinition, UserBadge.badge_id == BadgeDefinition.id)
            .where(UserBadge.user_id == user_id)
            .order_by(UserBadge.earned_at.desc())
        )
    ).all()

    return {
        "total_xp": profile.total_xp,
        "level": profile.level,
        "level_name": profile.level_name,
        "next_level_xp": next_xp,
        "xp_to_next_level": (next_xp - profile.total_xp) if next_xp else None,
        "contributions_count": profile.contributions_count,
        "verifications_count": profile.verifications_count,
        "current_streak_days": profile.current_streak_days,
        "longest_streak_days": profile.longest_streak_days,
        "badges": [
            {
                "badge_id": badge_def.id,
                "name": badge_def.name,
                "description": badge_def.description,
                "icon": badge_def.icon,
                "category": badge_def.category,
                "earned_at": ub.earned_at.isoformat() if ub.earned_at else None,
            }
            for ub, badge_def in badges
        ],
    }


async def get_leaderboard(
    db: AsyncSession,
    *,
    limit: int = 20,
    period: str = "all_time",
) -> list[dict[str, Any]]:
    if period == "weekly":
        cutoff = datetime.now(timezone.utc) - timedelta(days=7)
        stmt = (
            select(
                XpTransaction.user_id,
                func.sum(XpTransaction.amount).label("xp"),
            )
            .where(XpTransaction.created_at >= cutoff)
            .group_by(XpTransaction.user_id)
            .order_by(func.sum(XpTransaction.amount).desc())
            .limit(limit)
        )
        rows = (await db.execute(stmt)).all()
        entries = []
        for rank, (uid, xp) in enumerate(rows, 1):
            profile = await get_or_create_xp_profile(db, uid)
            entries.append({
                "rank": rank,
                "user_id": str(uid),
                "xp": int(xp),
                "level": profile.level,
                "level_name": profile.level_name,
            })
        return entries

    stmt = (
        select(UserXpProfile)
        .order_by(UserXpProfile.total_xp.desc())
        .limit(limit)
    )
    profiles = (await db.execute(stmt)).scalars().all()
    return [
        {
            "rank": rank,
            "user_id": str(p.user_id),
            "xp": p.total_xp,
            "level": p.level,
            "level_name": p.level_name,
            "contributions_count": p.contributions_count,
            "streak_days": p.current_streak_days,
        }
        for rank, p in enumerate(profiles, 1)
    ]


async def get_active_missions(
    db: AsyncSession,
    *,
    user_id: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc)
    stmt = (
        select(CommunityMission)
        .where(
            CommunityMission.is_active.is_(True),
            CommunityMission.starts_at <= now,
            CommunityMission.ends_at > now,
        )
        .order_by(CommunityMission.ends_at.asc())
    )
    missions = (await db.execute(stmt)).scalars().all()

    user_progress: dict[uuid.UUID, UserMissionProgress] = {}
    if user_id is not None:
        progress_rows = (
            await db.execute(
                select(UserMissionProgress).where(
                    UserMissionProgress.user_id == user_id
                )
            )
        ).scalars().all()
        user_progress = {p.mission_id: p for p in progress_rows}

    result = []
    for m in missions:
        progress = user_progress.get(m.id)
        result.append({
            "id": str(m.id),
            "title": m.title,
            "description": m.description,
            "mission_type": m.mission_type,
            "target_count": m.target_count,
            "xp_reward": m.xp_reward,
            "category_filter": m.category_filter,
            "zone": {
                "lat": m.zone_lat,
                "lng": m.zone_lng,
                "radius_m": m.zone_radius_m,
            } if m.zone_lat is not None else None,
            "starts_at": m.starts_at.isoformat(),
            "ends_at": m.ends_at.isoformat(),
            "user_progress": {
                "progress_count": progress.progress_count if progress else 0,
                "completed": progress.completed if progress else False,
            } if user_id else None,
        })
    return result


async def get_xp_history(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    limit: int = 50,
) -> list[dict[str, Any]]:
    stmt = (
        select(XpTransaction)
        .where(XpTransaction.user_id == user_id)
        .order_by(XpTransaction.created_at.desc())
        .limit(limit)
    )
    rows = (await db.execute(stmt)).scalars().all()
    return [
        {
            "id": str(tx.id),
            "amount": tx.amount,
            "reason": tx.reason,
            "resource_type": tx.resource_type,
            "resource_id": tx.resource_id,
            "created_at": tx.created_at.isoformat(),
        }
        for tx in rows
    ]
