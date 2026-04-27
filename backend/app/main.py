from pathlib import Path
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, Query
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from slowapi.errors import RateLimitExceeded
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, app_error_handler, validation_error_handler, unhandled_error_handler
from app.core.middleware import RequestIdMiddleware, SecurityHeadersMiddleware
from app.core.limiter import limiter, rate_limit_handler
from app.core.observability import MetricsMiddleware, metrics_response, set_ml_online_metrics_snapshot
from app.core.responses import ApiResponse, ErrorCode
from app.core.config import settings
from app.db.session import get_db
from app.models.contribution import Contribution, ContributionStatus
from app.services import traffic_model_service
from app.services.health_service import get_health_status
from app.api.v1.routes import auth
from app.api.v1.routes import map as map_router
from app.api.v1.routes import (
    ai_navigation,
    context,
    contributions,
    media,
    moderation,
    feed,
    ai,
    feedback,
    routing,
    alerts,
    contribute,
    predict,
    risk,
    privacy,
    me,
    places,
    navigation,
    navigation_live,
    gamification,
    verification,
    weather,
    map_enhanced,
    notifications,
    dashboard,
    smart_search,
    favorite_routes,
)

APP_DIR = Path(__file__).resolve().parent
DEMO_DIR = APP_DIR / "demo"

app = FastAPI(
    title="AfiBuild API",
    version="1.0.0",
    description="Plateforme de mobilité et cartographie contributive — Bénin",
    openapi_url="/v1/openapi.json",
    docs_url="/v1/docs",
    redoc_url="/v1/redoc",
)

app.state.limiter = limiter
app.add_middleware(MetricsMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestIdMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ALLOW_ORIGINS,
    allow_credentials=settings.CORS_ALLOW_CREDENTIALS,
    allow_methods=settings.CORS_ALLOW_METHODS,
    allow_headers=settings.CORS_ALLOW_HEADERS,
    expose_headers=settings.CORS_EXPOSE_HEADERS,
)

app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)
app.add_exception_handler(RateLimitExceeded, rate_limit_handler)
app.add_exception_handler(Exception, unhandled_error_handler)

if DEMO_DIR.exists():
    app.mount("/demo-assets", StaticFiles(directory=str(DEMO_DIR)), name="demo-assets")

app.include_router(auth.router, prefix="/v1")
app.include_router(map_router.router, prefix="/v1")
app.include_router(contributions.router, prefix="/v1")
app.include_router(feedback.router, prefix="/v1")
app.include_router(media.router, prefix="/v1")
app.include_router(moderation.router, prefix="/v1")
app.include_router(feed.router, prefix="/v1")
app.include_router(ai.router, prefix="/v1")
app.include_router(routing.router, prefix="/v1")
app.include_router(alerts.router, prefix="/v1")
app.include_router(contribute.router, prefix="/v1")
app.include_router(predict.router, prefix="/v1")
app.include_router(risk.router, prefix="/v1")
app.include_router(privacy.router, prefix="/v1")
app.include_router(me.router, prefix="/v1")
app.include_router(places.router, prefix="/v1")
app.include_router(navigation.router, prefix="/v1")
app.include_router(navigation_live.router, prefix="/v1")
app.include_router(context.router, prefix="/v1")
app.include_router(ai_navigation.router, prefix="/v1")
app.include_router(gamification.router, prefix="/v1")
app.include_router(verification.router, prefix="/v1")
app.include_router(weather.router, prefix="/v1")
app.include_router(map_enhanced.router, prefix="/v1")
app.include_router(notifications.router, prefix="/v1")
app.include_router(dashboard.router, prefix="/v1")
app.include_router(smart_search.router, prefix="/v1")
app.include_router(favorite_routes.router, prefix="/v1")


@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse(url="/demo", status_code=307)


@app.get("/demo", include_in_schema=False)
async def demo_console():
    demo_file = DEMO_DIR / "index.html"
    if not demo_file.exists():
        return JSONResponse(status_code=404, content={"detail": "Demo console unavailable"})
    return FileResponse(demo_file)


@app.get("/health", tags=["ops"])
async def health():
    payload = await get_health_status()
    status = payload["status"]
    if status == "down":
        return JSONResponse(status_code=503, content=payload)
    return JSONResponse(status_code=200, content=payload)


@app.get("/live", tags=["ops"])
async def liveness():
    return JSONResponse(status_code=200, content={"status": "alive"})


@app.get("/ready", tags=["ops"])
async def readiness():
    payload = await get_health_status()
    if payload["status"] != "ok":
        return JSONResponse(status_code=503, content=payload)
    return JSONResponse(status_code=200, content=payload)


@app.get("/v1/info", tags=["meta"])
async def api_info():
    return JSONResponse(
        status_code=200,
        content={
            "name": "AfiBuild API",
            "version": "1.0.0",
            "description": "Plateforme de mobilite et cartographie contributive — Benin",
            "docs": "/v1/docs",
            "redoc": "/v1/redoc",
            "openapi": "/v1/openapi.json",
            "endpoints_count": len(app.routes),
            "server_time": datetime.now(timezone.utc).isoformat(),
        },
    )


def _parse_bbox(value: str) -> tuple[float, float, float, float]:
    parts = [part.strip() for part in value.split(",")]
    if len(parts) != 4:
        raise AppError(ErrorCode.VALIDATION_ERROR, "bbox must be 'min_lng,min_lat,max_lng,max_lat'")

    try:
        min_lng, min_lat, max_lng, max_lat = [float(part) for part in parts]
    except ValueError as exc:
        raise AppError(ErrorCode.VALIDATION_ERROR, "bbox contains invalid coordinates") from exc

    if min_lat > max_lat or min_lng > max_lng:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Invalid bbox bounds")

    return min_lng, min_lat, max_lng, max_lat


@app.get("/v1/features", response_model=ApiResponse[dict], tags=["meta"])
async def feature_catalog(
    bbox: str | None = Query(None, description="min_lng,min_lat,max_lng,max_lat"),
    category: str | None = Query(None),
    limit: int = Query(200, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    if bbox:
        min_lng, min_lat, max_lng, max_lat = _parse_bbox(bbox)

        stmt = (
            select(Contribution)
            .where(
                Contribution.status == ContributionStatus.published,
                Contribution.published_at.is_not(None),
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

        rows = (await db.execute(stmt)).scalars().all()
        features = [
            {
                "type": "Feature",
                "id": str(row.id),
                "geometry": {
                    "type": "Point",
                    "coordinates": [float(row.lng), float(row.lat)],
                },
                "properties": {
                    "title": row.title,
                    "category": row.category,
                    "quality_score": row.quality_score,
                    "published_at": row.published_at.astimezone(timezone.utc).isoformat() if row.published_at else None,
                },
            }
            for row in rows
            if row.lat is not None and row.lng is not None
        ]

        return ApiResponse(
            data={
                "type": "FeatureCollection",
                "bbox": [min_lng, min_lat, max_lng, max_lat],
                "features": features,
                "count": len(features),
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "source": "contributions.published",
            }
        )

    return ApiResponse(
        data={
            "guest": {
                "read": [
                    "GET /health",
                    "GET /live",
                    "GET /ready",
                    "GET /v1/features",
                    "GET /v1/features?bbox=min_lng,min_lat,max_lng,max_lat",
                    "GET /v1/map/layers",
                    "GET /v1/map/heat/traffic",
                    "GET /v1/map/zones/public",
                    "GET /v1/feed",
                    "GET /v1/feed/viewport",
                    "WS /v1/feed/viewport/ws",
                    "GET /v1/contributions/public/{id}",
                    "GET /v1/alerts/public",
                    "GET /v1/alerts/public/bbox",
                    "WS /v1/alerts/public/ws",
                ],
                "actions": [
                    "POST /v1/routing/compute",
                    "POST /v1/routing/preview",
                    "POST /v1/routing/corridor-places",
                    "POST /v1/predict/traffic",
                    "POST /v1/navigation/instructions",
                    "POST /v1/ai/navigation/intent",
                    "POST /v1/ai/navigation/route-summary",
                    "POST /v1/ai/translate",
                ],
                "meta": [
                    "GET /v1/predict/traffic/meta",
                    "GET /v1/risk/zones",
                    "GET /v1/weather/current",
                    "POST /v1/weather/route",
                    "GET /v1/map/clusters",
                    "GET /v1/map/zone-stats",
                    "GET /v1/map/annotations",
                    "GET /v1/map/heatmap/contributions",
                    "GET /v1/map/heatmap/categories",
                    "GET /v1/gamification/leaderboard",
                    "GET /v1/gamification/missions",
                    "GET /v1/search/trending",
                    "GET /v1/search/suggestions",
                    "GET /v1/search/popular-nearby",
                ],
            },
            "authenticated": {
                "auth": [
                    "POST /v1/auth/register",
                    "POST /v1/auth/login",
                    "POST /v1/auth/refresh",
                    "GET /v1/auth/me",
                    "POST /v1/auth/password-reset/request",
                    "POST /v1/auth/otp/send (local)",
                    "POST /v1/auth/otp/verify (local)",
                    "POST /v1/auth/password-reset (local)",
                ],
                "contributions": [
                    "POST /v1/contribute",
                    "POST /v1/contributions",
                    "POST /v1/contributions/voice-report",
                    "POST /v1/contributions/photo-report",
                    "POST /v1/contributions/{id}/submit",
                    "GET /v1/contributions/{id}",
                    "GET /v1/contributions/mine",
                    "POST /v1/contributions/{id}/feedback",
                ],
                "alerts": [
                    "POST /v1/alerts/subscriptions",
                    "GET /v1/alerts/subscriptions",
                    "DELETE /v1/alerts/subscriptions/{id}",
                    "GET /v1/alerts",
                    "WS /v1/alerts/ws",
                ],
                "privacy": [
                    "GET /v1/privacy/consent/gps",
                    "POST /v1/privacy/consent/gps",
                    "GET /v1/privacy/modes",
                    "POST /v1/privacy/modes",
                    "POST /v1/telemetry/gps/batch",
                ],
                "trips": [
                    "GET /v1/me/trips",
                    "GET /v1/me/trips/{trip_id}",
                    "GET /v1/me/trips/{trip_id}/points",
                    "GET /v1/me/map/traces",
                    "DELETE /v1/me/privacy/data",
                    "GET /v1/me/search-history",
                    "DELETE /v1/me/search-history",
                    "GET /v1/me/places",
                    "POST /v1/me/places",
                    "PATCH /v1/me/places/{place_id}",
                    "DELETE /v1/me/places/{place_id}",
                    "POST /v1/me/places/{place_id}/mark-home",
                    "POST /v1/me/places/{place_id}/mark-work",
                ],
                "places": [
                    "GET /v1/places/search",
                    "GET /v1/places/reverse",
                    "GET /v1/places/{place_id}",
                    "GET /v1/places/{place_id}/reference-images",
                    "POST /v1/places/{place_id}/contribution-mission/accept",
                    "POST /v1/places/{place_id}/contribution-mission/complete",
                    "GET /v1/places/nearby",
                ],
                "map": [
                    "POST /v1/map/zones",
                    "GET /v1/map/zones/mine",
                    "POST /v1/map/zones/{label_id}/moderate",
                ],
                "navigation": [
                    "POST /v1/navigation/sessions",
                    "GET /v1/navigation/sessions",
                    "GET /v1/navigation/sessions/{session_id}",
                    "POST /v1/navigation/sessions/{session_id}/position",
                    "POST /v1/navigation/sessions/{session_id}/reroute",
                    "POST /v1/navigation/sessions/{session_id}/arrive",
                    "GET /v1/navigation/sessions/{session_id}/instructions",
                    "GET /v1/navigation/sessions/{session_id}/guidance",
                    "POST /v1/navigation/sessions/{session_id}/share",
                ],
                "ai": [
                    "POST /v1/ai/enrichments",
                    "GET /v1/ai/enrichments/{job_id}",
                    "POST /v1/ai/tts",
                    "POST /v1/ai/asr",
                    "POST /v1/ai/contribution/voice-intake",
                    "POST /v1/ai/contribution/quality-check",
                    "POST /v1/ai/photo/analyze",
                    "POST /v1/ai/contribution/deduplicate",
                ],
                "media": [
                    "POST /v1/media/presigned-url",
                ],
                "moderation": [
                    "GET /v1/moderation/queue",
                    "POST /v1/moderation/decisions",
                ],
                "gamification": [
                    "GET /v1/gamification/profile",
                    "GET /v1/gamification/xp/history",
                    "GET /v1/gamification/leaderboard",
                    "GET /v1/gamification/missions",
                ],
                "verification": [
                    "POST /v1/verification/vote",
                    "GET /v1/verification/status/{contribution_id}",
                    "GET /v1/verification/queue",
                ],
                "weather": [
                    "GET /v1/weather/current",
                    "POST /v1/weather/route",
                ],
                "map_enhanced": [
                    "POST /v1/map/annotations",
                    "POST /v1/map/annotations/{id}/agree",
                ],
                "notifications": [
                    "GET /v1/notifications",
                    "GET /v1/notifications/unread-count",
                    "POST /v1/notifications/mark-read",
                    "GET /v1/notifications/preferences",
                    "PUT /v1/notifications/preferences",
                ],
                "dashboard": [
                    "GET /v1/dashboard",
                ],
                "favorite_routes": [
                    "POST /v1/routes/favorites",
                    "GET /v1/routes/favorites",
                    "POST /v1/routes/favorites/{id}/use",
                    "DELETE /v1/routes/favorites/{id}",
                    "POST /v1/routes/recurring/detect",
                    "GET /v1/routes/recurring",
                    "POST /v1/routes/recurring/promote",
                ],
            },
        }
    )


@app.get("/metrics", tags=["ops"], include_in_schema=False)
async def metrics():
    try:
        online = await traffic_model_service.get_predict_online_metrics()
        set_ml_online_metrics_snapshot(
            fallback_rate=float(online.get("fallback_rate", 0.0)),
            error_p95_proxy=float(online.get("error_p95_proxy", 0.0)),
            feature_coverage=float(online.get("feature_coverage", 0.0)),
            samples=float(online.get("samples", 0.0)),
        )
    except Exception:
        pass
    return metrics_response()
