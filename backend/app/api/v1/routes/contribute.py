import uuid

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.routes.contributions import _build_suggested_fields, _normalize_category, _out
from app.core.deps import get_optional_current_user
from app.core.exceptions import AppError
from app.core.limiter import limiter
from app.core.responses import ApiResponse, ErrorCode
from app.db.session import get_db
from app.models.contribution import Contribution, ContributionStatus
from app.models.events import AuditLog
from app.models.user import User
from app.schemas.contribution import ContributeOut, ContributeRequest, ReportConfirmedFields
from app.services.ai_pipeline import extract_photo_report, extract_voice_report, transcribe_audio
from app.services.contribution_quality_service import apply_initial_duplicate_risk, enforce_suspicious_author_cooldown

router = APIRouter(prefix="/contribute", tags=["contributions"])


@router.post("", status_code=201, response_model=ApiResponse[ContributeOut])
@limiter.limit("30/minute")
async def unified_contribute(
    request: Request,
    body: ContributeRequest,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = request

    # Check idempotency only for authenticated users
    if idempotency_key and user:
        existing = (
            await db.execute(
                select(Contribution).where(
                    Contribution.idempotency_key == idempotency_key,
                    Contribution.author_id == user.id,
                )
            )
        ).scalar_one_or_none()
        if existing:
            return ApiResponse(
                data=ContributeOut(
                    mode="replay",
                    contribution=_out(existing),
                    idempotency_replayed=True,
                )
            )

    # Enforce cooldown only for authenticated users
    if user:
        await enforce_suspicious_author_cooldown(db, user)

    if body.kind == "text":
        return await _create_text(body, user, db, idempotency_key)
    if body.kind == "voice":
        return await _create_voice(body, user, db, idempotency_key)
    if body.kind == "photo":
        return await _create_photo(body, user, db, idempotency_key)

    raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid contribution kind")


async def _create_text(
    body: ContributeRequest,
    user: User | None,
    db: AsyncSession,
    idempotency_key: str | None,
):
    title = (body.title or "").strip()
    content = (body.body or "").strip()
    category = (body.category or body.category_hint or "").strip()

    if not title:
        raise AppError(ErrorCode.VALIDATION_ERROR, "title is required for text contribution")
    if not content:
        raise AppError(ErrorCode.VALIDATION_ERROR, "body is required for text contribution")
    if not category:
        raise AppError(ErrorCode.VALIDATION_ERROR, "category is required for text contribution")

    contribution = Contribution(
        id=uuid.uuid4(),
        author_id=user.id if user else None,
        title=title[:500],
        body=content,
        category=_normalize_category(category),
        lat=body.lat,
        lng=body.lng,
        media_refs=body.media_refs,
        idempotency_key=idempotency_key,
        status=ContributionStatus.draft,
    )
    duplicate_risk = await apply_initial_duplicate_risk(db, contribution)
    db.add(contribution)
    
    # Only create audit log for authenticated users
    if user:
        db.add(
            AuditLog(
                id=uuid.uuid4(),
                actor_id=user.id,
                action="contribution.unified.text.created",
                resource_type="contribution",
                resource_id=str(contribution.id),
                payload={"kind": "text", "duplicate_risk": duplicate_risk},
            )
        )

    await db.commit()
    await db.refresh(contribution)
    return ApiResponse(
        data=ContributeOut(
            mode="text",
            contribution=_out(contribution),
            confirmed=ReportConfirmedFields(
                title=title,
                body=content,
                category=category,
                lat=body.lat,
                lng=body.lng,
            ),
            provider_status="not_used",
        )
    )


async def _create_voice(
    body: ContributeRequest,
    user: User | None,
    db: AsyncSession,
    idempotency_key: str | None,
):
    audio_url = (body.audio_url or "").strip()
    if not audio_url:
        raise AppError(ErrorCode.VALIDATION_ERROR, "audio_url is required for voice contribution")

    transcript = ""
    provider_status = "ok"
    missing_fields: set[str] = set()

    try:
        transcript = await transcribe_audio(audio_url, body.lang)
    except Exception:
        provider_status = "degraded"
        missing_fields.add("transcript")

    if not transcript.strip():
        provider_status = "degraded"
        missing_fields.add("transcript")

    extracted: dict = {}
    if transcript:
        try:
            extracted = await extract_voice_report(transcript, body.category_hint)
        except Exception:
            provider_status = "degraded"

    extracted_provider_status = str(extracted.get("provider_status") or "").strip().lower()
    if extracted_provider_status in {"ok", "degraded", "not_used"}:
        provider_status = extracted_provider_status

    suggested = _build_suggested_fields(
        extracted,
        fallback_summary=(
            transcript.strip()[:120]
            if transcript.strip()
            else "Signalement vocal a confirmer"
        ),
        provider_status=provider_status,
        extra_missing=missing_fields,
    )

    lat = body.lat if body.lat is not None else suggested.inferred_lat
    lng = body.lng if body.lng is not None else suggested.inferred_lng
    category = _normalize_category(body.category_hint or suggested.incident_type)

    contribution = Contribution(
        id=uuid.uuid4(),
        author_id=user.id if user else None,
        title=suggested.summary[:500],
        body=transcript.strip() or "Transcription indisponible. Validation utilisateur requise.",
        category=category,
        lat=lat,
        lng=lng,
        media_refs=[audio_url, *[ref for ref in body.media_refs if str(ref).strip()]],
        idempotency_key=idempotency_key,
        status=ContributionStatus.draft,
    )
    duplicate_risk = await apply_initial_duplicate_risk(db, contribution)
    db.add(contribution)

    confirmed = ReportConfirmedFields(
        category=body.category_hint,
        lat=body.lat,
        lng=body.lng,
    )

    # Only create audit log for authenticated users
    if user:
        db.add(
            AuditLog(
                id=uuid.uuid4(),
                actor_id=user.id,
                action="contribution.unified.voice.created",
                resource_type="contribution",
                resource_id=str(contribution.id),
                payload={
                    "kind": "voice",
                    "suggested": suggested.model_dump(),
                    "confirmed": confirmed.model_dump(),
                    "duplicate_risk": duplicate_risk,
                },
            )
        )

    await db.commit()
    await db.refresh(contribution)
    return ApiResponse(
        data=ContributeOut(
            mode="voice",
            contribution=_out(contribution),
            suggested=suggested,
            confirmed=confirmed,
            provider_status=provider_status,
        )
    )


async def _create_photo(
    body: ContributeRequest,
    user: User | None,
    db: AsyncSession,
    idempotency_key: str | None,
):
    media_ref = (body.media_ref or "").strip()
    if not media_ref:
        raise AppError(ErrorCode.VALIDATION_ERROR, "media_ref is required for photo contribution")

    provider_status = "ok"
    extracted: dict = {}
    try:
        extracted = await extract_photo_report(media_ref, body.note, body.category_hint)
    except Exception:
        provider_status = "degraded"

    extracted_provider_status = str(extracted.get("provider_status") or "").strip().lower()
    if extracted_provider_status in {"ok", "degraded", "not_used"}:
        provider_status = extracted_provider_status

    suggested = _build_suggested_fields(
        extracted,
        fallback_summary=(
            body.note.strip()[:120]
            if body.note
            else "Signalement photo a confirmer"
        ),
        provider_status=provider_status,
        extra_missing={"description"} if not body.note else set(),
    )

    lat = body.lat if body.lat is not None else suggested.inferred_lat
    lng = body.lng if body.lng is not None else suggested.inferred_lng
    category = _normalize_category(body.category_hint or suggested.incident_type)

    contribution = Contribution(
        id=uuid.uuid4(),
        author_id=user.id if user else None,
        title=suggested.summary[:500],
        body=body.note or "Analyse photo proposee. Validation utilisateur requise.",
        category=category,
        lat=lat,
        lng=lng,
        media_refs=[media_ref],
        idempotency_key=idempotency_key,
        status=ContributionStatus.draft,
    )
    duplicate_risk = await apply_initial_duplicate_risk(db, contribution)
    db.add(contribution)

    confirmed = ReportConfirmedFields(
        category=body.category_hint,
        lat=body.lat,
        lng=body.lng,
    )

    # Only create audit log for authenticated users
    if user:
        db.add(
            AuditLog(
                id=uuid.uuid4(),
                actor_id=user.id,
                action="contribution.unified.photo.created",
                resource_type="contribution",
                resource_id=str(contribution.id),
                payload={
                    "kind": "photo",
                    "suggested": suggested.model_dump(),
                    "confirmed": confirmed.model_dump(),
                    "duplicate_risk": duplicate_risk,
                },
            )
        )

    await db.commit()
    await db.refresh(contribution)
    return ApiResponse(
        data=ContributeOut(
            mode="photo",
            contribution=_out(contribution),
            suggested=suggested,
            confirmed=confirmed,
            provider_status=provider_status,
        )
    )
