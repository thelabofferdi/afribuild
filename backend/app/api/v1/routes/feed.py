import asyncio
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError
from app.core.responses import ApiResponse, ErrorCode
from app.core.deps import get_optional_current_user
from app.db.session import AsyncSessionLocal, get_db
from app.models.contribution import Contribution, ContributionStatus
from app.models.user import User
from app.services.contribution_quality_service import public_contribution_cutoff

router = APIRouter(prefix="/feed", tags=["feed"])


def _encode_cursor(published_at: datetime, contribution_id: uuid.UUID) -> str:
    ts = published_at.astimezone(timezone.utc).isoformat()
    return f"{ts}|{contribution_id}"


def _decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    if "|" not in cursor:
        legacy_id = uuid.UUID(cursor)
        return datetime.min.replace(tzinfo=timezone.utc), legacy_id

    ts_raw, id_raw = cursor.rsplit("|", 1)
    ts = datetime.fromisoformat(ts_raw)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc), uuid.UUID(id_raw)


def _serialize_feed_item(contribution: Contribution) -> dict:
    return {
        "id": str(contribution.id),
        "title": contribution.title,
        "body": contribution.body,
        "category": contribution.category,
        "lat": contribution.lat,
        "lng": contribution.lng,
        "media_refs": contribution.media_refs or [],
        "quality_score": contribution.quality_score,
        "published_at": contribution.published_at.isoformat() if contribution.published_at else None,
    }


@router.get("", response_model=ApiResponse[dict])
async def get_feed(
    lat: float | None = Query(None),
    lng: float | None = Query(None),
    radius_m: int = Query(5000, le=50000),
    category: str | None = Query(None),
    cursor: str | None = Query(None),
    limit: int = Query(20, le=100),
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(Contribution)
        .where(
            Contribution.status == ContributionStatus.published,
            Contribution.published_at.is_not(None),
            Contribution.published_at >= public_contribution_cutoff(),
        )
        .order_by(Contribution.published_at.desc(), Contribution.id.desc())
        .limit(limit)
    )

    if category:
        stmt = stmt.where(Contribution.category == category)

    if cursor:
        try:
            cursor_published_at, cursor_id = _decode_cursor(cursor)
        except (ValueError, TypeError):
            raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid cursor")

        if cursor_published_at == datetime.min.replace(tzinfo=timezone.utc):
            stmt = stmt.where(Contribution.id < cursor_id)
        else:
            stmt = stmt.where(
                or_(
                    Contribution.published_at < cursor_published_at,
                    and_(Contribution.published_at == cursor_published_at, Contribution.id < cursor_id),
                )
            )

    # Geo filter (simple bbox if PostGIS not available, full ST_DWithin if lat/lng provided)
    if lat is not None and lng is not None:
        # Approximate degree offset: 1 deg ≈ 111km
        deg = radius_m / 111_000
        stmt = stmt.where(
            Contribution.lat.between(lat - deg, lat + deg),
            Contribution.lng.between(lng - deg, lng + deg),
        )

    rows = (await db.execute(stmt)).scalars().all()

    items = [_serialize_feed_item(r) for r in rows]
    next_cursor = (
        _encode_cursor(rows[-1].published_at, rows[-1].id)
        if len(rows) == limit and rows[-1].published_at
        else None
    )

    return ApiResponse(
        data={"items": items, "meta": {"ranking_version": "v0_recency", "next_cursor": next_cursor}}
    )


@router.get("/viewport", response_model=ApiResponse[dict])
async def get_feed_viewport(
    min_lat: float = Query(...),
    max_lat: float = Query(...),
    min_lng: float = Query(...),
    max_lng: float = Query(...),
    category: str | None = Query(None),
    cursor: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = user

    if min_lat > max_lat or min_lng > max_lng:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid viewport bounds")

    stmt = (
        select(Contribution)
        .where(
            Contribution.status == ContributionStatus.published,
            Contribution.published_at.is_not(None),
            Contribution.published_at >= public_contribution_cutoff(),
            Contribution.lat.is_not(None),
            Contribution.lng.is_not(None),
            Contribution.lat.between(min_lat, max_lat),
            Contribution.lng.between(min_lng, max_lng),
        )
        .order_by(Contribution.published_at.desc(), Contribution.id.desc())
        .limit(limit)
    )

    if category:
        stmt = stmt.where(Contribution.category == category)

    if cursor:
        try:
            cursor_published_at, cursor_id = _decode_cursor(cursor)
        except (ValueError, TypeError):
            raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid cursor")

        if cursor_published_at == datetime.min.replace(tzinfo=timezone.utc):
            stmt = stmt.where(Contribution.id < cursor_id)
        else:
            stmt = stmt.where(
                or_(
                    Contribution.published_at < cursor_published_at,
                    and_(Contribution.published_at == cursor_published_at, Contribution.id < cursor_id),
                )
            )

    rows = (await db.execute(stmt)).scalars().all()

    items = [_serialize_feed_item(r) for r in rows]
    next_cursor = (
        _encode_cursor(rows[-1].published_at, rows[-1].id)
        if len(rows) == limit and rows[-1].published_at
        else None
    )

    return ApiResponse(
        data={"items": items, "meta": {"ranking_version": "v0_recency", "next_cursor": next_cursor}}
    )


@router.websocket("/viewport/ws")
async def feed_viewport_ws(
    websocket: WebSocket,
    min_lat: float = Query(...),
    max_lat: float = Query(...),
    min_lng: float = Query(...),
    max_lng: float = Query(...),
    category: str | None = Query(None),
):
    if min_lat > max_lat or min_lng > max_lng:
        await websocket.close(code=4400)
        return

    await websocket.accept()
    watermark_ts = datetime.now(timezone.utc)
    watermark_id = uuid.UUID(int=0)

    try:
        while True:
            stmt = (
                select(Contribution)
                .where(
                    Contribution.status == ContributionStatus.published,
                    Contribution.published_at.is_not(None),
                    Contribution.published_at >= public_contribution_cutoff(),
                    Contribution.lat.is_not(None),
                    Contribution.lng.is_not(None),
                    Contribution.lat.between(min_lat, max_lat),
                    Contribution.lng.between(min_lng, max_lng),
                    or_(
                        Contribution.published_at > watermark_ts,
                        and_(
                            Contribution.published_at == watermark_ts,
                            Contribution.id > watermark_id,
                        ),
                    ),
                )
                .order_by(Contribution.published_at.asc(), Contribution.id.asc())
                .limit(50)
            )

            if category:
                stmt = stmt.where(Contribution.category == category)

            async with AsyncSessionLocal() as db:
                rows = (await db.execute(stmt)).scalars().all()

            if rows:
                last = rows[-1]
                watermark_ts, watermark_id = last.published_at, last.id
                await websocket.send_json(
                    {
                        "type": "feed_updates",
                        "items": [_serialize_feed_item(row) for row in rows],
                    }
                )

            await asyncio.sleep(settings.ALERTS_WS_POLL_INTERVAL_SECONDS)
    except (WebSocketDisconnect, RuntimeError):
        return
