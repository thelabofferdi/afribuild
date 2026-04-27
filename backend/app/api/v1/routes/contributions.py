import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import and_, or_, select

from app.core.limiter import limiter
from app.db.session import get_db
from app.models.contribution import Contribution, ContributionStatus
from app.models.events import AuditLog
from app.models.user import User
from app.schemas.contribution import (
    ContributionCreate,
    ContributionDraftReportOut,
    ContributionOut,
    PublicContributionOut,
    GeoHint,
    PhotoReportRequest,
    ReportConfirmedFields,
    ReportSuggestedFields,
    VoiceReportRequest,
)
from app.core.deps import get_current_user
from app.core.exceptions import AppError
from app.core.responses import ErrorCode, ApiResponse
from app.schemas.contribution import ExpressReportRequest
from app.services.ai_pipeline import (
    analyze_photo_vision,
    extract_photo_report,
    extract_voice_report,
    transcribe_audio,
    transcribe_audio_with_meta,
)

router = APIRouter(prefix="/contributions", tags=["contributions"])


def _encode_mine_cursor(created_at: datetime, contribution_id: uuid.UUID) -> str:
    ts = created_at.astimezone(timezone.utc).isoformat()
    return f"{ts}|{contribution_id}"


def _decode_mine_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    ts_raw, id_raw = cursor.rsplit("|", 1)
    ts = datetime.fromisoformat(ts_raw)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc), uuid.UUID(id_raw)


@router.post("", status_code=201, response_model=ApiResponse[ContributionOut])
async def create_contribution(
    body: ContributionCreate,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Idempotency: return existing if same key
    if idempotency_key:
        existing = (await db.execute(
            select(Contribution).where(Contribution.idempotency_key == idempotency_key)
        )).scalar_one_or_none()
        if existing:
            return ApiResponse(data=_out(existing))

    contribution = Contribution(
        id=uuid.uuid4(),
        author_id=user.id,
        title=body.title,
        body=body.body,
        category=body.category,
        lat=body.lat,
        lng=body.lng,
        media_refs=body.media_refs,
        idempotency_key=idempotency_key,
    )
    db.add(contribution)
    await db.commit()
    await db.refresh(contribution)
    return ApiResponse(data=_out(contribution))


@router.post("/voice-report", status_code=201, response_model=ApiResponse[ContributionDraftReportOut])
@limiter.limit("20/minute")
async def create_voice_report(
    request: Request,
    body: VoiceReportRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    transcript = ""
    provider_status = "ok"
    missing_fields: set[str] = set()

    try:
        transcript = await transcribe_audio(body.audio_url, body.lang)
    except Exception:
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
        fallback_summary=(transcript.strip()[:120] if transcript.strip() else "Signalement vocal a confirmer"),
        provider_status=provider_status,
        extra_missing=missing_fields,
    )

    lat = body.lat if body.lat is not None else suggested.inferred_lat
    lng = body.lng if body.lng is not None else suggested.inferred_lng
    category = _normalize_category(body.category_hint or suggested.incident_type)
    contribution = Contribution(
        id=uuid.uuid4(),
        author_id=user.id,
        title=suggested.summary[:500],
        body=transcript.strip() or "Transcription indisponible. Validation utilisateur requise.",
        category=category,
        lat=lat,
        lng=lng,
        media_refs=[body.audio_url],
        status=ContributionStatus.draft,
    )
    db.add(contribution)

    confirmed = ReportConfirmedFields(
        category=body.category_hint,
        lat=body.lat,
        lng=body.lng,
    )

    db.add(
        AuditLog(
            id=uuid.uuid4(),
            actor_id=user.id,
            action="contribution.voice_report.created",
            resource_type="contribution",
            resource_id=str(contribution.id),
            payload={
                "suggested": suggested.model_dump(),
                "confirmed": confirmed.model_dump(),
            },
        )
    )

    await db.commit()
    await db.refresh(contribution)
    return ApiResponse(
        data=ContributionDraftReportOut(
            contribution=_out(contribution),
            suggested=suggested,
            confirmed=confirmed,
        )
    )


@router.post("/photo-report", status_code=201, response_model=ApiResponse[ContributionDraftReportOut])
@limiter.limit("20/minute")
async def create_photo_report(
    request: Request,
    body: PhotoReportRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    provider_status = "ok"
    extracted: dict = {}
    try:
        extracted = await extract_photo_report(body.media_ref, body.note, body.category_hint)
    except Exception:
        provider_status = "degraded"

    extracted_provider_status = str(extracted.get("provider_status") or "").strip().lower()
    if extracted_provider_status in {"ok", "degraded", "not_used"}:
        provider_status = extracted_provider_status

    suggested = _build_suggested_fields(
        extracted,
        fallback_summary=(body.note.strip()[:120] if body.note else "Signalement photo a confirmer"),
        provider_status=provider_status,
        extra_missing={"description"} if not body.note else set(),
    )

    lat = body.lat if body.lat is not None else suggested.inferred_lat
    lng = body.lng if body.lng is not None else suggested.inferred_lng
    category = _normalize_category(body.category_hint or suggested.incident_type)

    contribution = Contribution(
        id=uuid.uuid4(),
        author_id=user.id,
        title=suggested.summary[:500],
        body=body.note or "Analyse photo proposee. Validation utilisateur requise.",
        category=category,
        lat=lat,
        lng=lng,
        media_refs=[body.media_ref],
        status=ContributionStatus.draft,
    )
    db.add(contribution)

    confirmed = ReportConfirmedFields(
        category=body.category_hint,
        lat=body.lat,
        lng=body.lng,
    )

    db.add(
        AuditLog(
            id=uuid.uuid4(),
            actor_id=user.id,
            action="contribution.photo_report.created",
            resource_type="contribution",
            resource_id=str(contribution.id),
            payload={
                "suggested": suggested.model_dump(),
                "confirmed": confirmed.model_dump(),
            },
        )
    )

    await db.commit()
    await db.refresh(contribution)
    return ApiResponse(
        data=ContributionDraftReportOut(
            contribution=_out(contribution),
            suggested=suggested,
            confirmed=confirmed,
        )
    )


@router.post("/{contribution_id}/submit", status_code=202, response_model=ApiResponse[ContributionOut])
async def submit_contribution(
    contribution_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    contribution = await _get_owned(contribution_id, user, db)
    if contribution.status != ContributionStatus.draft:
        raise AppError(ErrorCode.CONFLICT, "Only draft contributions can be submitted")
    contribution.status = ContributionStatus.submitted
    await db.commit()
    await db.refresh(contribution)
    return ApiResponse(data=_out(contribution))


@router.get("/mine", response_model=ApiResponse[dict])
async def list_my_contributions(
    status: str | None = None,
    cursor: str | None = None,
    limit: int = 20,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    limit = max(1, min(limit, 100))

    stmt = (
        select(Contribution)
        .where(Contribution.author_id == user.id)
        .order_by(Contribution.created_at.desc(), Contribution.id.desc())
        .limit(limit)
    )

    if status:
        normalized_status = status.strip().lower()
        valid_statuses = {item.value for item in ContributionStatus}
        if normalized_status not in valid_statuses:
            raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid contribution status")
        stmt = stmt.where(Contribution.status == ContributionStatus(normalized_status))

    if cursor:
        try:
            cursor_created_at, cursor_id = _decode_mine_cursor(cursor)
        except (ValueError, TypeError):
            raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid cursor")

        stmt = stmt.where(
            or_(
                Contribution.created_at < cursor_created_at,
                and_(Contribution.created_at == cursor_created_at, Contribution.id < cursor_id),
            )
        )

    rows = (await db.execute(stmt)).scalars().all()
    next_cursor = (
        _encode_mine_cursor(rows[-1].created_at, rows[-1].id)
        if len(rows) == limit and rows[-1].created_at
        else None
    )

    return ApiResponse(
        data={
            "items": [_out(row).model_dump() for row in rows],
            "meta": {"next_cursor": next_cursor},
        }
    )


@router.get("/public/{contribution_id}", response_model=ApiResponse[PublicContributionOut])
async def get_public_contribution(
    contribution_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    contribution: Contribution | None = await db.get(Contribution, contribution_id)
    if not contribution or contribution.status != ContributionStatus.published:
        raise AppError(ErrorCode.NOT_FOUND, "Contribution not found")

    return ApiResponse(data=_out_public(contribution))


@router.get("/{contribution_id}", response_model=ApiResponse[ContributionOut])
async def get_contribution(
    contribution_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    contribution: Contribution | None = await db.get(Contribution, contribution_id)
    if not contribution:
        raise AppError(ErrorCode.NOT_FOUND, "Contribution not found")

    # Visibility: owner sees all statuses; others only published
    from app.models.user import UserRole
    if contribution.author_id != user.id and user.role == UserRole.user:
        if contribution.status != ContributionStatus.published:
            raise AppError(ErrorCode.FORBIDDEN, "Contribution not accessible")

    return ApiResponse(data=_out(contribution))


def _out(c: Contribution) -> ContributionOut:
    return ContributionOut(
        id=str(c.id),
        author_id=str(c.author_id),
        title=c.title,
        body=c.body,
        category=c.category,
        status=c.status.value,
        lat=c.lat,
        lng=c.lng,
        media_refs=c.media_refs or [],
        quality_score=c.quality_score,
        policy_score=c.policy_score,
        spam_risk=c.spam_risk,
        created_at=c.created_at.isoformat(),
    )


def _out_public(c: Contribution) -> PublicContributionOut:
    return PublicContributionOut(
        id=str(c.id),
        title=c.title,
        body=c.body,
        category=c.category,
        status=c.status.value,
        lat=c.lat,
        lng=c.lng,
        media_refs=c.media_refs or [],
        quality_score=c.quality_score,
        policy_score=c.policy_score,
        spam_risk=c.spam_risk,
        created_at=c.created_at.isoformat(),
    )


def _normalize_category(value: str | None) -> str:
    raw = (value or "other").strip().lower()
    return raw[:100] if raw else "other"


def _build_suggested_fields(
    extracted: dict,
    *,
    fallback_summary: str,
    provider_status: str,
    extra_missing: set[str] | None = None,
) -> ReportSuggestedFields:
    inferred = extracted.get("inferred_location") or {}
    missing = {
        str(item).strip()
        for item in (extracted.get("missing_fields") or [])
        if str(item).strip()
    }
    if extra_missing:
        missing.update(extra_missing)

    confidence_raw = extracted.get("confidence")
    try:
        confidence = float(confidence_raw)
    except (TypeError, ValueError):
        confidence = 0.3 if provider_status == "degraded" else 0.5
    confidence = max(0.0, min(1.0, confidence))

    normalized_provider_status = provider_status if provider_status in {"ok", "degraded", "not_used"} else "degraded"

    inferred_lat = _safe_float(inferred.get("lat"))
    inferred_lng = _safe_float(inferred.get("lng"))

    raw_severity = str(extracted.get("severity") or "unknown").strip().lower()
    severity = raw_severity if raw_severity in {"low", "medium", "high", "unknown"} else "unknown"

    return ReportSuggestedFields(
        incident_type=str(extracted.get("incident_type") or extracted.get("category") or "unknown"),
        severity=severity,
        summary=str(extracted.get("summary") or fallback_summary or "Information a confirmer"),
        inferred_lat=inferred_lat,
        inferred_lng=inferred_lng,
        geo_hint=GeoHint(lat=inferred_lat, lng=inferred_lng),
        confidence_score=confidence,
        confidence=confidence,
        missing_fields=sorted(missing),
        provider_status=normalized_provider_status,
    )


def _safe_float(value) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


async def _get_owned(contribution_id: uuid.UUID, user: User, db: AsyncSession) -> Contribution:
    contribution: Contribution | None = await db.get(Contribution, contribution_id)
    if not contribution:
        raise AppError(ErrorCode.NOT_FOUND, "Contribution not found")
    if contribution.author_id != user.id:
        raise AppError(ErrorCode.FORBIDDEN, "Not your contribution")
    return contribution


@router.post("/express-report", status_code=201, response_model=ApiResponse[ContributionOut])
@limiter.limit("30/minute")
async def create_express_report(
    request: Request,
    body: ExpressReportRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Signalement express 1-tap : position + note vocale et/ou photo optionnelle.
    Créé directement en statut auto_screened (bypass du draft).
    """
    title = "Signalement rapide"
    body_text = "Signalement express sans description."
    category = "incident"
    media_refs: list[str] = []

    if body.audio_url:
        try:
            asr = await transcribe_audio_with_meta(body.audio_url, body.lang)
            transcript = str(asr.get("transcript") or asr.get("text") or "").strip()
            if transcript:
                body_text = transcript[:500]
                title = transcript[:80] if len(transcript) >= 10 else title
        except Exception:
            pass

    if body.photo_url:
        try:
            vision = await analyze_photo_vision(body.photo_url)
            cat = str(vision.get("suggested_category") or "").strip()
            if cat:
                category = cat
                if title == "Signalement rapide":
                    title = f"{cat.capitalize()} signalé"
            media_refs = [body.photo_url]
        except Exception:
            pass

    contribution = Contribution(
        id=uuid.uuid4(),
        author_id=user.id,
        title=title[:500],
        body=body_text[:2000],
        category=category[:100],
        status=ContributionStatus.auto_screened,
        lat=body.lat,
        lng=body.lng,
        media_refs=media_refs,
    )
    db.add(contribution)
    db.add(AuditLog(
        id=uuid.uuid4(),
        actor_id=user.id,
        action="contribution.express_report.created",
        resource_type="contribution",
        resource_id=str(contribution.id),
        payload={"lat": body.lat, "lng": body.lng, "category": category},
        request_id=request.headers.get("X-Request-Id"),
    ))
    await db.commit()
    await db.refresh(contribution)
    return ApiResponse(data=_out(contribution))
