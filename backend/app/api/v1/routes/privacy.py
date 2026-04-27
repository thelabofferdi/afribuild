import logging
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_current_user
from app.core.exceptions import AppError
from app.core.limiter import limiter
from app.core.observability import incr_telemetry_gps_batch, incr_telemetry_gps_points
from app.core.responses import ApiResponse, ErrorCode
from app.db.session import get_db, AsyncSessionLocal
from app.models.events import AuditLog
from app.models.user import User
from app.schemas.privacy import (
    GpsConsentOut,
    GpsConsentRequest,
    PrivacyModesOut,
    PrivacyModesRequest,
    GpsTelemetryBatchIn,
    GpsTelemetryBatchOut,
)
from app.services.privacy_service import (
    consent_to_dict,
    get_gps_consent,
    get_idempotency_result,
    ingest_gps_telemetry_batch,
    is_gps_consent_enabled,
    privacy_modes_to_dict,
    set_idempotency_result,
    upsert_gps_consent,
    upsert_privacy_modes,
)

router = APIRouter(tags=["privacy"])

_logger = logging.getLogger(__name__)


async def _background_aggregate(user_id: uuid.UUID) -> None:
    """Déclenché après un batch GPS accepté : map-match puis agrégation en tuiles publiques."""
    async with AsyncSessionLocal() as db:
        try:
            from app.services.trip_service import map_match_telemetry_v1
            from app.services.gps_aggregation_service import aggregate_matched_gps_to_tiles
            await map_match_telemetry_v1(db, limit=5000)
            await aggregate_matched_gps_to_tiles(db)
        except Exception:
            _logger.warning("background_aggregate failed for user %s", user_id, exc_info=True)


def _validate_idempotency_key(value: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Idempotency-Key must not be empty")
    if len(normalized) > 255:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Idempotency-Key too long")
    return normalized


@router.get("/privacy/consent/gps", response_model=ApiResponse[GpsConsentOut])
@limiter.limit("90/minute")
async def get_privacy_gps_consent(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    consent = await get_gps_consent(db, user.id)
    return ApiResponse(data=GpsConsentOut(**consent_to_dict(consent)))


@router.post("/privacy/consent/gps", response_model=ApiResponse[GpsConsentOut])
@limiter.limit("30/minute")
async def upsert_privacy_gps_consent(
    request: Request,
    body: GpsConsentRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    payload = await upsert_gps_consent(
        db,
        user_id=user.id,
        enabled=body.enabled,
        consent_version=body.consent_version,
        source=body.source,
        request_id=request.headers.get("X-Request-Id"),
    )
    return ApiResponse(data=GpsConsentOut(**payload))


@router.get("/privacy/modes", response_model=ApiResponse[PrivacyModesOut])
@limiter.limit("90/minute")
async def get_privacy_modes(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request
    consent = await get_gps_consent(db, user.id)
    return ApiResponse(data=PrivacyModesOut(**privacy_modes_to_dict(consent)))


@router.post("/privacy/modes", response_model=ApiResponse[PrivacyModesOut])
@limiter.limit("30/minute")
async def upsert_privacy_modes_route(
    request: Request,
    body: PrivacyModesRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    payload = await upsert_privacy_modes(
        db,
        user_id=user.id,
        private_tracking_enabled=body.private_tracking_enabled,
        public_contribution_enabled=body.public_contribution_enabled,
        consent_version=body.consent_version,
        source=body.source,
        request_id=request.headers.get("X-Request-Id"),
    )
    return ApiResponse(data=PrivacyModesOut(**payload))


@router.post("/telemetry/gps/batch", response_model=ApiResponse[GpsTelemetryBatchOut])
@limiter.limit("60/minute")
async def ingest_telemetry_gps_batch(
    request: Request,
    body: GpsTelemetryBatchIn,
    background_tasks: BackgroundTasks,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    normalized_key = _validate_idempotency_key(idempotency_key)

    if len(body.points) > int(settings.GPS_BATCH_MAX_POINTS):
        raise AppError(
            ErrorCode.VALIDATION_ERROR,
            f"Batch exceeds max size ({settings.GPS_BATCH_MAX_POINTS})",
        )

    if not await is_gps_consent_enabled(db, user.id):
        incr_telemetry_gps_batch("consent_denied")
        raise AppError(ErrorCode.FORBIDDEN, "GPS telemetry consent is disabled")

    replay = await get_idempotency_result(user.id, normalized_key)
    if replay is not None:
        replay_output = {
            **replay,
            "idempotency_replayed": True,
        }
        incr_telemetry_gps_batch("replay")
        incr_telemetry_gps_points(
            accepted_count=int(replay_output.get("accepted_count", 0)),
            rejection_reasons=dict(replay_output.get("rejection_reasons") or {}),
        )
        return ApiResponse(data=GpsTelemetryBatchOut(**replay_output))

    result = await ingest_gps_telemetry_batch(
        db,
        user_id=user.id,
        idempotency_key=normalized_key,
        points=[point.model_dump() for point in body.points],
    )
    await set_idempotency_result(user.id, normalized_key, result)

    db.add(
        AuditLog(
            id=uuid.uuid4(),
            actor_id=user.id,
            action="telemetry.gps.batch.ingested",
            resource_type="gps_telemetry_raw_v1",
            resource_id=None,
            payload={
                "accepted_count": result["accepted_count"],
                "rejected_count": result["rejected_count"],
                "rejection_reasons": result["rejection_reasons"],
                "batch_size": result["batch_size"],
            },
            request_id=request.headers.get("X-Request-Id"),
        )
    )
    await db.commit()

    if result["accepted_count"] > 0:
        background_tasks.add_task(_background_aggregate, user.id)

    if result["accepted_count"] > 0 and result["rejected_count"] == 0:
        batch_result = "accepted"
    elif result["accepted_count"] > 0:
        batch_result = "partial"
    else:
        batch_result = "rejected"
    incr_telemetry_gps_batch(batch_result)
    incr_telemetry_gps_points(
        accepted_count=result["accepted_count"],
        rejection_reasons=result["rejection_reasons"],
    )

    return ApiResponse(data=GpsTelemetryBatchOut(**result, idempotency_replayed=False))
