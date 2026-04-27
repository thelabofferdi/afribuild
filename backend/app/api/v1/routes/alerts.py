import asyncio
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request, WebSocket, WebSocketDisconnect
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_current_user, resolve_user_from_token
from app.core.exceptions import AppError
from app.core.limiter import limiter
from app.core.responses import ApiResponse, ErrorCode
from app.db.session import AsyncSessionLocal, get_db
from app.models.alerts import AlertEvent, AlertSubscription
from app.models.user import User
from app.schemas.alerts import AlertSubscriptionCreate, AlertSubscriptionOut
from app.services.alerts_service import (
    encode_alert_cursor,
    decode_alert_cursor,
    fetch_alerts_for_user,
    fetch_new_alerts_for_user,
)

router = APIRouter(prefix="/alerts", tags=["alerts"])


def _normalize_categories(categories: list[str]) -> list[str]:
    return sorted({category.strip().lower() for category in categories if category.strip()})


def _subscription_out(subscription: AlertSubscription) -> AlertSubscriptionOut:
    return AlertSubscriptionOut(
        id=str(subscription.id),
        user_id=str(subscription.user_id),
        center_lat=float(subscription.center_lat),
        center_lng=float(subscription.center_lng),
        radius_m=float(subscription.radius_m),
        categories=list(subscription.categories or []),
        transport_mode=subscription.transport_mode,
        is_active=bool(subscription.is_active),
        created_at=subscription.created_at.astimezone(timezone.utc).isoformat(),
    )


def _serialize_public_event(event: AlertEvent) -> dict:
    return {
        "id": str(event.id),
        "contribution_id": str(event.contribution_id) if event.contribution_id else None,
        "source": event.source,
        "category": event.category,
        "severity": event.severity,
        "lat": event.lat,
        "lng": event.lng,
        "payload": event.payload or {},
        "created_at": event.created_at.astimezone(timezone.utc).isoformat(),
    }


def _apply_public_geo_filter(stmt, lat: float | None, lng: float | None, radius_m: int):
    if (lat is None) != (lng is None):
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            "lat and lng must be provided together",
        )

    if lat is None or lng is None:
        return stmt

    deg = radius_m / 111_000
    return stmt.where(
        AlertEvent.lat.is_not(None),
        AlertEvent.lng.is_not(None),
        AlertEvent.lat.between(lat - deg, lat + deg),
        AlertEvent.lng.between(lng - deg, lng + deg),
    )


def _parse_iso_datetime(value: str | None, *, field_name: str) -> datetime | None:
    if value is None:
        return None

    try:
        ts = datetime.fromisoformat(value)
    except (ValueError, TypeError):
        raise AppError(ErrorCode.VALIDATION_ERROR, f"Invalid {field_name}")

    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc)


def _normalize_aggregate_key(value: str | None) -> str:
    if value is None:
        return "unknown"
    key = str(value).strip()
    return key or "unknown"


@router.post("/subscriptions", response_model=ApiResponse[AlertSubscriptionOut])
@limiter.limit("20/minute")
async def create_subscription(
    request: Request,
    body: AlertSubscriptionCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    subscription = AlertSubscription(
        id=uuid.uuid4(),
        user_id=user.id,
        center_lat=body.center_lat,
        center_lng=body.center_lng,
        radius_m=body.radius_m,
        categories=_normalize_categories(body.categories),
        transport_mode=body.transport_mode,
        is_active=True,
    )
    db.add(subscription)
    await db.commit()
    await db.refresh(subscription)
    return ApiResponse(data=_subscription_out(subscription))


@router.get("/subscriptions", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def list_subscriptions(
    request: Request,
    include_inactive: bool = Query(False),
    limit: int = Query(50, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(AlertSubscription)
        .where(AlertSubscription.user_id == user.id)
        .order_by(AlertSubscription.created_at.desc(), AlertSubscription.id.desc())
        .limit(limit)
    )
    if not include_inactive:
        stmt = stmt.where(AlertSubscription.is_active.is_(True))

    rows = (await db.execute(stmt)).scalars().all()
    return ApiResponse(data={"items": [_subscription_out(row).model_dump() for row in rows]})


@router.delete("/subscriptions/{subscription_id}", response_model=ApiResponse[AlertSubscriptionOut])
@limiter.limit("20/minute")
async def deactivate_subscription(
    subscription_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(AlertSubscription).where(
        AlertSubscription.id == subscription_id,
        AlertSubscription.user_id == user.id,
    )
    subscription = (await db.execute(stmt)).scalar_one_or_none()
    if not subscription:
        raise AppError(ErrorCode.NOT_FOUND, "Subscription not found")

    subscription.is_active = False
    await db.commit()
    await db.refresh(subscription)
    return ApiResponse(data=_subscription_out(subscription))


@router.get("", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def list_alerts(
    request: Request,
    cursor: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if cursor:
        try:
            decode_alert_cursor(cursor)
        except (ValueError, TypeError):
            raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid cursor")

    items, next_cursor = await fetch_alerts_for_user(db, user.id, cursor, limit)
    return ApiResponse(data={"items": items, "meta": {"next_cursor": next_cursor}})


@router.get("/public", response_model=ApiResponse[dict])
@limiter.limit("120/minute")
async def list_public_alerts(
    request: Request,
    cursor: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    lat: float | None = Query(None),
    lng: float | None = Query(None),
    radius_m: int = Query(5000, ge=100, le=50000),
    category: str | None = Query(None),
    severity: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    if cursor:
        try:
            decode_alert_cursor(cursor)
        except (ValueError, TypeError):
            raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid cursor")

    stmt = select(AlertEvent).order_by(AlertEvent.created_at.desc(), AlertEvent.id.desc())
    if cursor:
        cursor_ts, cursor_id = decode_alert_cursor(cursor)
        stmt = stmt.where(
            or_(
                AlertEvent.created_at < cursor_ts,
                and_(AlertEvent.created_at == cursor_ts, AlertEvent.id < cursor_id),
            )
        )

    if category:
        stmt = stmt.where(AlertEvent.category == category)
    if severity:
        stmt = stmt.where(AlertEvent.severity == severity)
    stmt = _apply_public_geo_filter(stmt, lat, lng, radius_m)

    rows = (await db.execute(stmt.limit(limit))).scalars().all()
    next_cursor = None
    if len(rows) == limit:
        last = rows[-1]
        next_cursor = encode_alert_cursor(last.created_at, last.id)

    return ApiResponse(data={"items": [_serialize_public_event(row) for row in rows], "meta": {"next_cursor": next_cursor}})


@router.get("/public/bbox", response_model=ApiResponse[dict])
@limiter.limit("120/minute")
async def list_public_alerts_bbox(
    request: Request,
    min_lat: float = Query(...),
    max_lat: float = Query(...),
    min_lng: float = Query(...),
    max_lng: float = Query(...),
    category: str | None = Query(None),
    severity: str | None = Query(None),
    since: str | None = Query(None),
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    _ = request

    if min_lat > max_lat or min_lng > max_lng:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid bbox bounds")

    since_ts = _parse_iso_datetime(since, field_name="since")

    filters = [
        AlertEvent.lat.is_not(None),
        AlertEvent.lng.is_not(None),
        AlertEvent.lat.between(min_lat, max_lat),
        AlertEvent.lng.between(min_lng, max_lng),
    ]
    if category:
        filters.append(AlertEvent.category == category)
    if severity:
        filters.append(AlertEvent.severity == severity)
    if since_ts:
        filters.append(AlertEvent.created_at >= since_ts)

    rows = (
        (
            await db.execute(
                select(AlertEvent)
                .where(*filters)
                .order_by(AlertEvent.created_at.desc(), AlertEvent.id.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )

    category_rows = (
        await db.execute(
            select(AlertEvent.category, func.count(AlertEvent.id))
            .where(*filters)
            .group_by(AlertEvent.category)
        )
    ).all()
    severity_rows = (
        await db.execute(
            select(AlertEvent.severity, func.count(AlertEvent.id))
            .where(*filters)
            .group_by(AlertEvent.severity)
        )
    ).all()
    total_count = (
        await db.execute(
            select(func.count(AlertEvent.id)).where(*filters)
        )
    ).scalar_one()

    by_category = {
        _normalize_aggregate_key(key): int(count)
        for key, count in sorted(category_rows, key=lambda item: (_normalize_aggregate_key(item[0]),))
    }
    by_severity = {
        _normalize_aggregate_key(key): int(count)
        for key, count in sorted(severity_rows, key=lambda item: (_normalize_aggregate_key(item[0]),))
    }

    return ApiResponse(
        data={
            "items": [_serialize_public_event(row) for row in rows],
            "aggregates": {
                "by_category": by_category,
                "by_severity": by_severity,
            },
            "meta": {"total_count": int(total_count)},
        }
    )


def _extract_ws_token(websocket: WebSocket) -> str | None:
    token = websocket.query_params.get("token")
    if token:
        return token

    auth_header = websocket.headers.get("authorization")
    if not auth_header:
        return None
    scheme, _, raw_token = auth_header.partition(" ")
    if scheme.lower() != "bearer" or not raw_token:
        return None
    return raw_token


@router.websocket("/ws")
async def alerts_ws(websocket: WebSocket):
    token = _extract_ws_token(websocket)
    if not token:
        await websocket.close(code=4401)
        return

    try:
        async with AsyncSessionLocal() as db:
            user = await resolve_user_from_token(db, token)
    except Exception:
        await websocket.close(code=4401)
        return
    if not user or not user.is_active:
        await websocket.close(code=4401)
        return

    user_id = user.id

    await websocket.accept()
    watermark_ts = datetime.now(timezone.utc)
    watermark_id = uuid.UUID(int=0)

    try:
        while True:
            async with AsyncSessionLocal() as db:
                items, watermark = await fetch_new_alerts_for_user(
                    db,
                    user_id,
                    watermark_ts,
                    watermark_id,
                    limit=25,
                )
            watermark_ts, watermark_id = watermark

            if items:
                await websocket.send_json({"type": "alerts", "items": items})

            await asyncio.sleep(settings.ALERTS_WS_POLL_INTERVAL_SECONDS)
    except WebSocketDisconnect:
        return


@router.websocket("/public/ws")
async def public_alerts_ws(
    websocket: WebSocket,
    category: str | None = Query(None),
    severity: str | None = Query(None),
    lat: float | None = Query(None),
    lng: float | None = Query(None),
    radius_m: int = Query(5000, ge=100, le=50000),
):
    try:
        _apply_public_geo_filter(select(AlertEvent), lat, lng, radius_m)
    except AppError:
        await websocket.close(code=4400)
        return

    await websocket.accept()
    watermark_ts = datetime.now(timezone.utc)
    watermark_id = uuid.UUID(int=0)

    try:
        while True:
            stmt = (
                select(AlertEvent)
                .where(
                    or_(
                        AlertEvent.created_at > watermark_ts,
                        and_(
                            AlertEvent.created_at == watermark_ts,
                            AlertEvent.id > watermark_id,
                        ),
                    )
                )
                .order_by(AlertEvent.created_at.asc(), AlertEvent.id.asc())
            )

            if category:
                stmt = stmt.where(AlertEvent.category == category)
            if severity:
                stmt = stmt.where(AlertEvent.severity == severity)
            stmt = _apply_public_geo_filter(stmt, lat, lng, radius_m)

            async with AsyncSessionLocal() as db:
                rows = (await db.execute(stmt.limit(50))).scalars().all()

            if rows:
                last = rows[-1]
                watermark_ts, watermark_id = last.created_at, last.id
                await websocket.send_json(
                    {
                        "type": "public_alerts",
                        "items": [_serialize_public_event(row) for row in rows],
                    }
                )

            await asyncio.sleep(settings.ALERTS_WS_POLL_INTERVAL_SECONDS)
    except (WebSocketDisconnect, RuntimeError):
        return
