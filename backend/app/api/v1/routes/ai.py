import uuid
from fastapi import APIRouter, BackgroundTasks, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user, get_optional_current_user
from app.core.exceptions import AppError
from app.core.limiter import limiter
from app.core.responses import ApiResponse, ErrorCode
from app.core.config import settings
from app.db.session import get_db, AsyncSessionLocal
from app.models.contribution import Contribution, ContributionStatus
from app.models.events import AiEnrichment
from app.models.user import User
from app.services.ai_pipeline import (
    AiTask,
    analyze_photo_vision,
    run_enrichment,
    synthesize_speech_with_meta,
    transcribe_audio_with_meta,
)
from app.services.ai_assistant_service import (
    analyze_photo as assistant_analyze_photo,
    deduplicate_contribution,
    detect_navigation_intent,
    quality_check,
    summarize_route,
    translate_text,
    voice_intake,
)

router = APIRouter(prefix="/ai", tags=["ai"])

VALID_TASKS: set[AiTask] = {"classify", "tag", "summarize", "toxicity"}


class EnrichmentRequest(BaseModel):
    contribution_id: str
    tasks: list[AiTask] = ["classify", "tag", "summarize", "toxicity"]


class EnrichmentOut(BaseModel):
    job_id: str
    contribution_id: str
    status: str
    tasks: list[str]
    eta_seconds: int = 30


async def _background_enrich(job_id: str, contribution_id: uuid.UUID, text: str, tasks: list[AiTask]):
    """Runs in background; opens its own DB session (BackgroundTasks outlive request)."""
    async with AsyncSessionLocal() as db:
        await run_enrichment(job_id, contribution_id, text, tasks, db)


@router.post("/enrichments", status_code=202, response_model=ApiResponse[EnrichmentOut])
@limiter.limit("20/minute")
async def create_enrichment(
    request: Request,
    body: EnrichmentRequest,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    invalid = set(body.tasks) - VALID_TASKS
    if invalid:
        raise AppError(ErrorCode.VALIDATION_ERROR, f"Unknown tasks: {invalid}")

    contribution: Contribution | None = await db.get(Contribution, uuid.UUID(body.contribution_id))
    if not contribution:
        raise AppError(ErrorCode.NOT_FOUND, "Contribution not found")

    if contribution.status not in (
        ContributionStatus.submitted,
        ContributionStatus.auto_screened,
        ContributionStatus.human_review,
    ):
        raise AppError(ErrorCode.CONFLICT, "Contribution not in enrichable state")

    job_id = str(uuid.uuid4())
    text = f"{contribution.title}\n\n{contribution.body}"

    # Persist pending record
    enrichment = AiEnrichment(
        id=uuid.uuid4(),
        contribution_id=contribution.id,
        job_id=job_id,
        tasks=body.tasks,
        model_name=settings.AI_DEFAULT_MODEL,
        model_version="v0",
        status="pending",
    )
    db.add(enrichment)

    # Advance contribution status
    contribution.status = ContributionStatus.auto_screened
    await db.commit()

    background_tasks.add_task(_background_enrich, job_id, contribution.id, text, body.tasks)

    return ApiResponse(data=EnrichmentOut(
        job_id=job_id,
        contribution_id=body.contribution_id,
        status="pending",
        tasks=body.tasks,
    ))


@router.get("/enrichments/{job_id}", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def get_enrichment(
    request: Request,
    job_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import select
    enrichment = (await db.execute(
        select(AiEnrichment).where(AiEnrichment.job_id == job_id)
    )).scalar_one_or_none()

    if not enrichment:
        raise AppError(ErrorCode.NOT_FOUND, "Job not found")

    return ApiResponse(data={
        "job_id": enrichment.job_id,
        "contribution_id": str(enrichment.contribution_id),
        "status": enrichment.status,
        "tasks": enrichment.tasks,
        "results": enrichment.results,
        "confidence": enrichment.confidence,
        "model": enrichment.model_name,
        "completed_at": enrichment.completed_at.isoformat() if enrichment.completed_at else None,
    })


# ── Voice endpoints (Lewisnote afri-voice + afri-asr) ──────────────────────

class TtsRequest(BaseModel):
    text: str
    lang: str = "fon"  # Fon par défaut — voir https://build.lewisnote.com/documentation/afri-voice-tts


class AsrRequest(BaseModel):
    audio_url: str
    lang: str = "fon"


class VoiceIntakeRequest(BaseModel):
    audio_url: str | None = None
    transcript: str | None = None
    lang: str = "fon"
    category_hint: str | None = None
    lat: float | None = None
    lng: float | None = None


class NavigationIntentRequest(BaseModel):
    utterance: str
    context: dict | None = None


class ContributionQualityCheckRequest(BaseModel):
    title: str | None = None
    body: str | None = None
    category: str | None = None
    lat: float | None = None
    lng: float | None = None
    media_refs: list[str] = Field(default_factory=list)


class RouteSummaryRequest(BaseModel):
    alternatives: list[dict]
    signals_on_route: list[dict] = Field(default_factory=list)


class TranslateRequest(BaseModel):
    text: str
    source_lang: str = "auto"
    target_lang: str = "fr"


class PhotoAnalyzeRequest(BaseModel):
    media_ref: str
    note: str | None = None
    category_hint: str | None = None


class ContributionDeduplicateRequest(BaseModel):
    contribution_id: str | None = None
    title: str | None = None
    body: str | None = None
    category: str | None = None
    lat: float | None = None
    lng: float | None = None
    threshold: float = 0.82


@router.post("/tts", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def text_to_speech(
    request: Request,
    body: TtsRequest,
    user: User = Depends(get_current_user),
):
    """Synthese vocale avec fallback multi-provider et metadata de qualite."""
    payload = await synthesize_speech_with_meta(body.text, body.lang)
    return ApiResponse(data=payload)


@router.post("/asr", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def speech_to_text(
    request: Request,
    body: AsrRequest,
    user: User = Depends(get_current_user),
):
    """Transcription audio avec fallback multi-provider et metadata de qualite."""
    payload = await transcribe_audio_with_meta(body.audio_url, body.lang)
    return ApiResponse(data=payload)


@router.post("/contribution/voice-intake", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def contribution_voice_intake(
    request: Request,
    body: VoiceIntakeRequest,
    user: User = Depends(get_current_user),
):
    _ = (request, user)
    payload = await voice_intake(
        audio_url=body.audio_url,
        transcript=body.transcript,
        lang=body.lang,
        category_hint=body.category_hint,
        lat=body.lat,
        lng=body.lng,
    )
    return ApiResponse(data=payload)


@router.post("/navigation/intent", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def navigation_intent(
    request: Request,
    body: NavigationIntentRequest,
    user: User | None = Depends(get_optional_current_user),
):
    _ = (request, user)
    return ApiResponse(data=detect_navigation_intent(utterance=body.utterance, context=body.context))


@router.post("/contribution/quality-check", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def contribution_quality_check(
    request: Request,
    body: ContributionQualityCheckRequest,
    user: User = Depends(get_current_user),
):
    _ = (request, user)
    payload = quality_check(
        title=body.title,
        body=body.body,
        category=body.category,
        lat=body.lat,
        lng=body.lng,
        media_refs=body.media_refs,
    )
    return ApiResponse(data=payload)


@router.post("/navigation/route-summary", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def navigation_route_summary(
    request: Request,
    body: RouteSummaryRequest,
    user: User | None = Depends(get_optional_current_user),
):
    _ = (request, user)
    payload = summarize_route(alternatives=body.alternatives, signals_on_route=body.signals_on_route)
    return ApiResponse(data=payload)


@router.post("/translate", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def ai_translate(
    request: Request,
    body: TranslateRequest,
    user: User | None = Depends(get_optional_current_user),
):
    _ = (request, user)
    payload = await translate_text(
        text=body.text,
        source_lang=body.source_lang,
        target_lang=body.target_lang,
    )
    return ApiResponse(data=payload)


@router.post("/photo/analyze", response_model=ApiResponse[dict])
@limiter.limit("40/minute")
async def ai_photo_analyze(
    request: Request,
    body: PhotoAnalyzeRequest,
    user: User = Depends(get_current_user),
):
    _ = (request, user)
    payload = await assistant_analyze_photo(
        media_ref=body.media_ref,
        note=body.note,
        category_hint=body.category_hint,
    )
    # Enrichissement vision (gpt-5.4-mini) si une URL est fournie
    vision_result = None
    if body.media_ref and str(body.media_ref).startswith("http"):
        try:
            vision_result = await analyze_photo_vision(body.media_ref, note=body.note)
        except Exception:
            pass
    payload["vision_analysis"] = vision_result
    return ApiResponse(data=payload)


@router.post("/contribution/deduplicate", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def contribution_deduplicate(
    request: Request,
    body: ContributionDeduplicateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ = (request, user)
    contribution_uuid = uuid.UUID(body.contribution_id) if body.contribution_id else None
    payload = await deduplicate_contribution(
        db,
        contribution_id=contribution_uuid,
        title=body.title,
        body=body.body,
        category=body.category,
        lat=body.lat,
        lng=body.lng,
        threshold=float(body.threshold),
    )
    return ApiResponse(data=payload)


# ── Enhanced TTS/ASR endpoints (v1) ────────────────────────────────────────

class TtsPrewarmRequest(BaseModel):
    lang: str = "fon"
    force: bool = False
    route_instructions: list[dict] | None = None


class TtsBatchRequest(BaseModel):
    items: list[dict]  # List of {"text": str, "lang": str}
    max_concurrent: int = 5


class ContextualInstructionRequest(BaseModel):
    base_text: str
    instruction_type: str
    distance_m: float
    speed_kmh: float = 0.0
    prev_instruction_type: str | None = None
    traffic_status: str = "fluide"
    lang: str = "fr"
    landmark_name: str | None = None


@router.post("/tts/prewarm", response_model=ApiResponse[dict])
@limiter.limit("5/minute")
async def prewarm_tts(
    request: Request,
    body: TtsPrewarmRequest,
    user: User = Depends(get_current_user),
):
    """
    Pre-genere audio TTS pour phrases standard ou instructions navigation.
    Reduit latence en navigation en pre-cachant les phrases courantes.
    """
    from app.services.tts_prewarm_service import (
        prewarm_standard_phrases,
        prewarm_route_instructions,
    )
    
    _ = (request, user)
    
    if body.route_instructions:
        # Prewarm instructions specifiques d'un itineraire
        result = await prewarm_route_instructions(
            body.route_instructions,
            body.lang
        )
    else:
        # Prewarm phrases standard
        result = await prewarm_standard_phrases(body.lang, force=body.force)
    
    return ApiResponse(data=result)


@router.post("/tts/batch", response_model=ApiResponse[dict])
@limiter.limit("10/minute")
async def batch_tts(
    request: Request,
    body: TtsBatchRequest,
    user: User = Depends(get_current_user),
):
    """
    Synthetise plusieurs textes en parallele.
    Utile pour pre-generer instructions de navigation.
    """
    from app.services.tts_prewarm_service import batch_synthesize
    
    _ = (request, user)
    
    items = [(item.get("text", ""), item.get("lang", "fon")) for item in body.items]
    result = await batch_synthesize(items, max_concurrent=body.max_concurrent)
    
    return ApiResponse(data=result)


@router.get("/tts/cache/stats", response_model=ApiResponse[dict])
@limiter.limit("30/minute")
async def tts_cache_stats(
    request: Request,
    user: User = Depends(get_current_user),
):
    """Retourne statistiques du cache TTS."""
    from app.services.tts_cache_service import get_cache_stats
    
    _ = (request, user)
    stats = await get_cache_stats()
    
    return ApiResponse(data=stats)


@router.post("/tts/contextual", response_model=ApiResponse[dict])
@limiter.limit("60/minute")
async def contextual_tts(
    request: Request,
    body: ContextualInstructionRequest,
    user: User = Depends(get_current_user),
):
    """
    Genere instruction contextualisee avec TTS.
    Enrichit avec distance, urgence, trafic, landmarks.
    """
    from app.services.contextual_instructions_service import (
        contextualize_instruction,
        InstructionContext,
    )
    
    _ = (request, user)
    
    # Construire contexte
    context = InstructionContext(
        distance_m=body.distance_m,
        speed_kmh=body.speed_kmh,
        prev_instruction_type=body.prev_instruction_type,
        traffic_status=body.traffic_status,
        has_landmark=bool(body.landmark_name),
        landmark_name=body.landmark_name,
    )
    
    # Contextualiser instruction
    contextualized_text = contextualize_instruction(
        base_text=body.base_text,
        instruction_type=body.instruction_type,
        context=context,
        lang=body.lang,
    )
    
    # Generer TTS
    tts_result = await synthesize_speech_with_meta(contextualized_text, body.lang)
    
    return ApiResponse(data={
        "original_text": body.base_text,
        "contextualized_text": contextualized_text,
        "instruction_type": body.instruction_type,
        "distance_m": body.distance_m,
        "lang": body.lang,
        **tts_result,
    })
