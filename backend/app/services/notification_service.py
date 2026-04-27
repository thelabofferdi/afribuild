"""Persistent notification centre — create, list, mark-read, count unread."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notifications import NotificationPreference, UserNotification

NOTIFICATION_CATEGORIES: set[str] = {
    "contribution",
    "verification",
    "gamification",
    "alert",
    "community",
    "system",
    "route",
}

CATEGORY_ICONS: dict[str, str] = {
    "contribution": "file-text",
    "verification": "check-circle",
    "gamification": "trophy",
    "alert": "alert-triangle",
    "community": "users",
    "system": "bell",
    "route": "navigation",
}


async def create_notification(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    category: str,
    title: str,
    body: str | None = None,
    action_url: str | None = None,
) -> dict[str, Any]:
    """Create a notification for a user (respecting preferences)."""
    cat = category if category in NOTIFICATION_CATEGORIES else "system"

    pref = (
        await db.execute(
            select(NotificationPreference).where(
                NotificationPreference.user_id == user_id,
                NotificationPreference.category == cat,
            )
        )
    ).scalar_one_or_none()

    if pref is not None and not pref.enabled:
        return {"created": False, "reason": "category_disabled"}

    notif = UserNotification(
        user_id=user_id,
        category=cat,
        title=title,
        body=body,
        icon=CATEGORY_ICONS.get(cat, "bell"),
        action_url=action_url,
    )
    db.add(notif)
    await db.flush()

    return {
        "created": True,
        "id": str(notif.id),
        "category": notif.category,
        "title": notif.title,
    }


async def list_notifications(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    unread_only: bool = False,
    category: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Return paginated notifications for a user."""
    filters = [UserNotification.user_id == user_id]
    if unread_only:
        filters.append(UserNotification.is_read.is_(False))
    if category:
        filters.append(UserNotification.category == category)

    total_q = select(func.count(UserNotification.id)).where(*filters)
    total = (await db.execute(total_q)).scalar_one()

    rows = (
        await db.execute(
            select(UserNotification)
            .where(*filters)
            .order_by(UserNotification.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
    ).scalars().all()

    items = [
        {
            "id": str(n.id),
            "category": n.category,
            "title": n.title,
            "body": n.body,
            "icon": n.icon,
            "action_url": n.action_url,
            "is_read": n.is_read,
            "created_at": n.created_at.isoformat(),
        }
        for n in rows
    ]

    return {"items": items, "meta": {"total": total, "offset": offset, "limit": limit}}


async def count_unread(db: AsyncSession, *, user_id: uuid.UUID) -> dict[str, Any]:
    """Return unread count overall and per category."""
    rows = (
        await db.execute(
            select(UserNotification.category, func.count(UserNotification.id))
            .where(
                UserNotification.user_id == user_id,
                UserNotification.is_read.is_(False),
            )
            .group_by(UserNotification.category)
        )
    ).all()

    by_category = {cat: int(cnt) for cat, cnt in rows}
    total = sum(by_category.values())

    return {"total": total, "by_category": by_category}


async def mark_read(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    notification_ids: list[str] | None = None,
    mark_all: bool = False,
) -> dict[str, Any]:
    """Mark specific notifications or all as read."""
    if mark_all:
        result = await db.execute(
            update(UserNotification)
            .where(
                UserNotification.user_id == user_id,
                UserNotification.is_read.is_(False),
            )
            .values(is_read=True)
        )
        return {"marked": result.rowcount}

    if not notification_ids:
        return {"marked": 0}

    uuids = [uuid.UUID(nid) for nid in notification_ids]
    result = await db.execute(
        update(UserNotification)
        .where(
            UserNotification.user_id == user_id,
            UserNotification.id.in_(uuids),
            UserNotification.is_read.is_(False),
        )
        .values(is_read=True)
    )
    return {"marked": result.rowcount}


async def get_preferences(
    db: AsyncSession, *, user_id: uuid.UUID
) -> list[dict[str, Any]]:
    """Return notification preferences for all categories."""
    rows = (
        await db.execute(
            select(NotificationPreference).where(
                NotificationPreference.user_id == user_id
            )
        )
    ).scalars().all()

    saved = {p.category: p for p in rows}
    result = []
    for cat in sorted(NOTIFICATION_CATEGORIES):
        pref = saved.get(cat)
        result.append(
            {
                "category": cat,
                "enabled": pref.enabled if pref else True,
                "priority": pref.priority if pref else 1,
            }
        )
    return result


async def update_preference(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    category: str,
    enabled: bool,
) -> dict[str, Any]:
    """Toggle a notification category on/off."""
    if category not in NOTIFICATION_CATEGORIES:
        from app.core.exceptions import AppError
        from app.core.responses import ErrorCode

        raise AppError(ErrorCode.VALIDATION_ERROR, f"Unknown category: {category}")

    pref = (
        await db.execute(
            select(NotificationPreference).where(
                NotificationPreference.user_id == user_id,
                NotificationPreference.category == category,
            )
        )
    ).scalar_one_or_none()

    if pref is None:
        pref = NotificationPreference(
            user_id=user_id, category=category, enabled=enabled
        )
        db.add(pref)
    else:
        pref.enabled = enabled

    await db.flush()
    return {"category": category, "enabled": enabled}


async def cleanup_old_notifications(
    db: AsyncSession, *, days: int = 90
) -> dict[str, Any]:
    """Delete notifications older than N days (maintenance task)."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    from sqlalchemy import delete

    result = await db.execute(
        delete(UserNotification).where(UserNotification.created_at < cutoff)
    )
    return {"deleted": result.rowcount}
