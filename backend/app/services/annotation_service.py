"""Collaborative map annotations — road quality, accessibility, local knowledge."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.core.responses import ErrorCode
from app.models.annotations import AnnotationAgreement, MapAnnotation
from app.services.gamification_service import award_xp

ANNOTATION_TYPES = {
    "road_quality",
    "accessibility",
    "lighting",
    "flood_risk",
    "traffic_density",
    "noise",
    "safety",
    "parking",
    "public_transport",
    "other",
}

XP_ANNOTATION_CREATE = 15
XP_ANNOTATION_AGREE = 5


async def create_annotation(
    db: AsyncSession,
    *,
    author_id: uuid.UUID,
    annotation_type: str,
    lat: float,
    lng: float,
    rating: int,
    comment: str | None = None,
    tags: str | None = None,
) -> dict[str, Any]:
    if annotation_type not in ANNOTATION_TYPES:
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            f"annotation_type must be one of: {', '.join(sorted(ANNOTATION_TYPES))}",
        )

    if not 1 <= rating <= 5:
        raise AppError(ErrorCode.VALIDATION_ERROR, "rating must be between 1 and 5")

    annotation = MapAnnotation(
        id=uuid.uuid4(),
        author_id=author_id,
        annotation_type=annotation_type,
        lat=lat,
        lng=lng,
        rating=rating,
        comment=comment,
        tags=tags,
    )
    db.add(annotation)

    xp_result = await award_xp(
        db,
        user_id=author_id,
        amount=XP_ANNOTATION_CREATE,
        reason="contribution_annotation",
        resource_type="annotation",
        resource_id=str(annotation.id),
    )

    await db.flush()

    return {
        "id": str(annotation.id),
        "annotation_type": annotation_type,
        "lat": lat,
        "lng": lng,
        "rating": rating,
        "comment": comment,
        "tags": tags,
        "created_at": annotation.created_at.isoformat() if annotation.created_at else None,
        "xp": xp_result,
    }


async def agree_annotation(
    db: AsyncSession,
    *,
    annotation_id: uuid.UUID,
    user_id: uuid.UUID,
    agrees: bool,
) -> dict[str, Any]:
    annotation = await db.get(MapAnnotation, annotation_id)
    if annotation is None:
        raise AppError(ErrorCode.NOT_FOUND, "Annotation not found")

    if annotation.author_id == user_id:
        raise AppError(ErrorCode.FORBIDDEN, "Cannot agree/disagree with your own annotation")

    existing = (
        await db.execute(
            select(AnnotationAgreement).where(
                AnnotationAgreement.annotation_id == annotation_id,
                AnnotationAgreement.user_id == user_id,
            )
        )
    ).scalar_one_or_none()

    if existing is not None:
        raise AppError(ErrorCode.CONFLICT, "You have already voted on this annotation")

    agreement = AnnotationAgreement(
        id=uuid.uuid4(),
        annotation_id=annotation_id,
        user_id=user_id,
        agrees=1 if agrees else -1,
    )
    db.add(agreement)

    xp_result = await award_xp(
        db,
        user_id=user_id,
        amount=XP_ANNOTATION_AGREE,
        reason="verification_annotation",
        resource_type="annotation",
        resource_id=str(annotation_id),
    )

    await db.flush()

    agree_count = (
        await db.execute(
            select(func.count(AnnotationAgreement.id)).where(
                AnnotationAgreement.annotation_id == annotation_id,
                AnnotationAgreement.agrees == 1,
            )
        )
    ).scalar() or 0

    disagree_count = (
        await db.execute(
            select(func.count(AnnotationAgreement.id)).where(
                AnnotationAgreement.annotation_id == annotation_id,
                AnnotationAgreement.agrees == -1,
            )
        )
    ).scalar() or 0

    return {
        "annotation_id": str(annotation_id),
        "your_vote": "agree" if agrees else "disagree",
        "agree_count": agree_count,
        "disagree_count": disagree_count,
        "xp": xp_result,
    }


async def get_annotations_in_viewport(
    db: AsyncSession,
    *,
    min_lat: float,
    max_lat: float,
    min_lng: float,
    max_lng: float,
    annotation_type: str | None = None,
    limit: int = 200,
) -> dict[str, Any]:
    stmt = (
        select(MapAnnotation)
        .where(
            MapAnnotation.lat.between(min_lat, max_lat),
            MapAnnotation.lng.between(min_lng, max_lng),
        )
        .order_by(MapAnnotation.created_at.desc())
        .limit(limit)
    )

    if annotation_type and annotation_type in ANNOTATION_TYPES:
        stmt = stmt.where(MapAnnotation.annotation_type == annotation_type)

    annotations = (await db.execute(stmt)).scalars().all()

    items = []
    for a in annotations:
        agree_count = (
            await db.execute(
                select(func.count(AnnotationAgreement.id)).where(
                    AnnotationAgreement.annotation_id == a.id,
                    AnnotationAgreement.agrees == 1,
                )
            )
        ).scalar() or 0

        disagree_count = (
            await db.execute(
                select(func.count(AnnotationAgreement.id)).where(
                    AnnotationAgreement.annotation_id == a.id,
                    AnnotationAgreement.agrees == -1,
                )
            )
        ).scalar() or 0

        reliability = _compute_reliability(agree_count, disagree_count)

        items.append({
            "id": str(a.id),
            "author_id": str(a.author_id),
            "annotation_type": a.annotation_type,
            "lat": float(a.lat),
            "lng": float(a.lng),
            "rating": a.rating,
            "comment": a.comment,
            "tags": a.tags,
            "agree_count": agree_count,
            "disagree_count": disagree_count,
            "reliability": round(reliability, 2),
            "created_at": a.created_at.isoformat() if a.created_at else None,
        })

    return {
        "items": items,
        "meta": {"count": len(items)},
    }


def _compute_reliability(agrees: int, disagrees: int) -> float:
    total = agrees + disagrees
    if total == 0:
        return 0.5
    return agrees / total
