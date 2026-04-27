"""
Observability: structured logging + Prometheus metrics (RED pattern).
Exposes /metrics for Prometheus scraping.
"""
import time
import logging
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

logger = logging.getLogger("afribuild")
logging.basicConfig(
    level=logging.INFO,
    format='{"time":"%(asctime)s","level":"%(levelname)s","msg":"%(message)s"}',
)

# Optional prometheus_client — graceful fallback if not installed
try:
    from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

    REQUEST_COUNT = Counter(
        "http_requests_total", "Total HTTP requests", ["method", "endpoint", "status"]
    )
    REQUEST_LATENCY = Histogram(
        "http_request_duration_seconds", "HTTP request latency", ["method", "endpoint"],
        buckets=[0.05, 0.1, 0.2, 0.3, 0.5, 1.0, 2.0, 5.0],
    )
    AUTH_REDIS_ERRORS = Counter(
        "auth_redis_errors_total",
        "Redis errors during authentication protections",
        ["operation"],
    )
    TELEMETRY_GPS_BATCHES = Counter(
        "telemetry_gps_batches_total",
        "GPS telemetry batch requests",
        ["result"],
    )
    TELEMETRY_GPS_POINTS = Counter(
        "telemetry_gps_points_total",
        "GPS telemetry points by outcome and reason",
        ["outcome", "reason"],
    )
    MAP_HEAT_CACHE_EVENTS = Counter(
        "map_heat_cache_events_total",
        "Map heat cache events",
        ["outcome"],
    )
    AI_AUDIO_PROVIDER_CALLS = Counter(
        "ai_audio_provider_calls_total",
        "AI audio provider calls by endpoint/provider/outcome",
        ["endpoint", "provider", "outcome"],
    )
    AI_AUDIO_FALLBACK_EVENTS = Counter(
        "ai_audio_fallback_events_total",
        "AI audio fallback events by endpoint/stage",
        ["endpoint", "stage"],
    )
    NAV_GUIDANCE_GENERATION = Counter(
        "nav_guidance_generation_total",
        "Navigation guidance generation events by source and outcome",
        ["source", "outcome"],
    )
    NAV_GUIDANCE_LANDMARK_HITS = Counter(
        "nav_guidance_landmark_hits_total",
        "Navigation landmark attachment events",
        ["outcome"],
    )
    NAV_GUIDANCE_FALLBACK = Counter(
        "nav_guidance_fallback_total",
        "Navigation guidance fallback events by stage",
        ["stage"],
    )
    NAV_GUIDANCE_OFFROUTE = Counter(
        "nav_guidance_offroute_total",
        "Navigation off-route detections",
    )
    NAV_GUIDANCE_ANNOUNCE = Counter(
        "nav_guidance_announce_total",
        "Navigation instruction announcements by mode",
        ["mode"],
    )
    ROUTING_PREVIEW_REQUESTS = Counter(
        "routing_preview_requests_total",
        "Routing preview requests by mode and outcome",
        ["mode", "outcome"],
    )
    ROUTING_PREVIEW_CACHE_EVENTS = Counter(
        "routing_preview_cache_events_total",
        "Routing preview cache events",
        ["outcome"],
    )
    ROUTING_CORRIDOR_PLACES_REQUESTS = Counter(
        "routing_corridor_places_requests_total",
        "Routing corridor places requests by mode and outcome",
        ["mode", "outcome"],
    )
    ROUTING_LANDMARK_PREVIEW_HITS = Counter(
        "routing_landmark_preview_hits_total",
        "Routing preview landmark hits by mode",
        ["mode"],
    )
    ROUTING_PREVIEW_ALTERNATIVE_COUNT = Histogram(
        "routing_preview_alternative_count_histogram",
        "Routing preview alternatives count",
        buckets=[1, 2, 3, 4],
    )
    SPATIAL_CONTEXT_PREWARM = Counter(
        "spatial_context_prewarm_total",
        "Spatial context prewarm outcomes",
        ["outcome"],
    )
    SPATIAL_CONTEXT_LATENCY = Histogram(
        "spatial_context_latency_seconds",
        "Spatial context endpoint latency",
        ["endpoint"],
        buckets=[0.02, 0.05, 0.1, 0.2, 0.3, 0.5, 0.8, 1.5, 3.0],
    )
    SPATIAL_CONTEXT_CACHE_EVENTS = Counter(
        "spatial_context_cache_events_total",
        "Spatial context cache events",
        ["layer", "outcome"],
    )
    SPATIAL_CONTEXT_FEATURES_SELECTED = Counter(
        "spatial_context_features_selected_total",
        "Spatial context selected features by category",
        ["category"],
    )
    SPATIAL_CONTEXT_CUES_GENERATED = Counter(
        "spatial_context_cues_generated_total",
        "Spatial context cues generation events",
        ["outcome"],
    )
    SPATIAL_CONTEXT_LIVE_UPDATES = Counter(
        "spatial_context_live_updates_total",
        "Spatial context live update events",
        ["outcome"],
    )
    ML_ONLINE_FALLBACK_RATE = Gauge(
        "ml_online_fallback_rate",
        "Online ETA model fallback rate",
    )
    ML_ONLINE_ERROR_P95_PROXY_SECONDS = Gauge(
        "ml_online_error_p95_proxy_seconds",
        "Online ETA model p95 absolute error proxy in seconds",
    )
    ML_ONLINE_FEATURE_COVERAGE_RATIO = Gauge(
        "ml_online_feature_coverage_ratio",
        "Online ETA model feature coverage ratio",
    )
    ML_ONLINE_SAMPLES = Gauge(
        "ml_online_samples",
        "Online ETA metrics sample count",
    )
    PROMETHEUS_AVAILABLE = True
except ImportError:
    ML_ONLINE_FALLBACK_RATE = None
    ML_ONLINE_ERROR_P95_PROXY_SECONDS = None
    ML_ONLINE_FEATURE_COVERAGE_RATIO = None
    ML_ONLINE_SAMPLES = None
    NAV_GUIDANCE_GENERATION = None
    NAV_GUIDANCE_LANDMARK_HITS = None
    NAV_GUIDANCE_FALLBACK = None
    NAV_GUIDANCE_OFFROUTE = None
    NAV_GUIDANCE_ANNOUNCE = None
    ROUTING_PREVIEW_REQUESTS = None
    ROUTING_PREVIEW_CACHE_EVENTS = None
    ROUTING_CORRIDOR_PLACES_REQUESTS = None
    ROUTING_LANDMARK_PREVIEW_HITS = None
    ROUTING_PREVIEW_ALTERNATIVE_COUNT = None
    SPATIAL_CONTEXT_PREWARM = None
    SPATIAL_CONTEXT_LATENCY = None
    SPATIAL_CONTEXT_CACHE_EVENTS = None
    SPATIAL_CONTEXT_FEATURES_SELECTED = None
    SPATIAL_CONTEXT_CUES_GENERATED = None
    SPATIAL_CONTEXT_LIVE_UPDATES = None
    PROMETHEUS_AVAILABLE = False


def _clip(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _safe_float(value: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


class MetricsMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        start = time.perf_counter()
        response = await call_next(request)
        duration = time.perf_counter() - start

        endpoint = request.url.path
        method = request.method
        status = str(response.status_code)

        logger.info(f"method={method} path={endpoint} status={status} duration={duration:.3f}s")

        if PROMETHEUS_AVAILABLE:
            REQUEST_COUNT.labels(method=method, endpoint=endpoint, status=status).inc()
            REQUEST_LATENCY.labels(method=method, endpoint=endpoint).observe(duration)

        return response


def metrics_response():
    if not PROMETHEUS_AVAILABLE:
        return Response("prometheus_client not installed", media_type="text/plain", status_code=503)
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def incr_auth_redis_error(operation: str) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    AUTH_REDIS_ERRORS.labels(operation=operation).inc()


def incr_telemetry_gps_batch(result: str) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    TELEMETRY_GPS_BATCHES.labels(result=result).inc()


def incr_telemetry_gps_points(*, accepted_count: int, rejection_reasons: dict[str, int]) -> None:
    if not PROMETHEUS_AVAILABLE:
        return

    if accepted_count > 0:
        TELEMETRY_GPS_POINTS.labels(outcome="accepted", reason="ok").inc(float(accepted_count))

    for reason, count in rejection_reasons.items():
        if count <= 0:
            continue
        TELEMETRY_GPS_POINTS.labels(outcome="rejected", reason=str(reason)).inc(float(count))


def incr_map_heat_cache_event(*, outcome: str) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    MAP_HEAT_CACHE_EVENTS.labels(outcome=str(outcome)).inc()


def incr_ai_audio_provider_call(*, endpoint: str, provider: str, outcome: str) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    AI_AUDIO_PROVIDER_CALLS.labels(
        endpoint=str(endpoint),
        provider=str(provider),
        outcome=str(outcome),
    ).inc()


def incr_ai_audio_fallback(*, endpoint: str, stage: str) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    AI_AUDIO_FALLBACK_EVENTS.labels(endpoint=str(endpoint), stage=str(stage)).inc()


def incr_nav_guidance_generation(*, source: str, outcome: str) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    NAV_GUIDANCE_GENERATION.labels(source=str(source), outcome=str(outcome)).inc()


def incr_nav_guidance_landmark_hits(*, outcome: str, count: int = 1) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    NAV_GUIDANCE_LANDMARK_HITS.labels(outcome=str(outcome)).inc(max(0.0, float(count)))


def incr_nav_guidance_fallback(*, stage: str, count: int = 1) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    NAV_GUIDANCE_FALLBACK.labels(stage=str(stage)).inc(max(0.0, float(count)))


def incr_nav_guidance_offroute() -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    NAV_GUIDANCE_OFFROUTE.inc()


def incr_nav_guidance_announce(*, mode: str) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    NAV_GUIDANCE_ANNOUNCE.labels(mode=str(mode)).inc()


def incr_routing_preview_request(*, mode: str, outcome: str) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    ROUTING_PREVIEW_REQUESTS.labels(mode=str(mode), outcome=str(outcome)).inc()


def incr_routing_preview_cache_event(*, outcome: str) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    ROUTING_PREVIEW_CACHE_EVENTS.labels(outcome=str(outcome)).inc()


def incr_routing_corridor_places_request(*, mode: str, outcome: str) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    ROUTING_CORRIDOR_PLACES_REQUESTS.labels(mode=str(mode), outcome=str(outcome)).inc()


def incr_routing_landmark_preview_hits(*, mode: str, count: int = 1) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    ROUTING_LANDMARK_PREVIEW_HITS.labels(mode=str(mode)).inc(max(0.0, float(count)))


def observe_routing_preview_alternative_count(*, count: int) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    ROUTING_PREVIEW_ALTERNATIVE_COUNT.observe(max(0.0, float(count)))


def set_ml_online_metrics_snapshot(
    *,
    fallback_rate: float,
    error_p95_proxy: float,
    feature_coverage: float,
    samples: float,
) -> None:
    if not PROMETHEUS_AVAILABLE:
        return

    ML_ONLINE_FALLBACK_RATE.set(_clip(_safe_float(fallback_rate), 0.0, 1.0))
    ML_ONLINE_ERROR_P95_PROXY_SECONDS.set(max(0.0, _safe_float(error_p95_proxy)))
    ML_ONLINE_FEATURE_COVERAGE_RATIO.set(_clip(_safe_float(feature_coverage), 0.0, 1.0))
    ML_ONLINE_SAMPLES.set(max(0.0, _safe_float(samples)))


def incr_spatial_context_prewarm(*, outcome: str) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    SPATIAL_CONTEXT_PREWARM.labels(outcome=str(outcome)).inc()


def observe_spatial_context_latency(*, endpoint: str, seconds: float) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    SPATIAL_CONTEXT_LATENCY.labels(endpoint=str(endpoint)).observe(max(0.0, float(seconds)))


def incr_spatial_context_cache_event(*, layer: str, outcome: str) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    SPATIAL_CONTEXT_CACHE_EVENTS.labels(layer=str(layer), outcome=str(outcome)).inc()


def incr_spatial_context_features_selected(*, category: str, count: int = 1) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    SPATIAL_CONTEXT_FEATURES_SELECTED.labels(category=str(category)).inc(max(0.0, float(count)))


def incr_spatial_context_cues_generated(*, outcome: str, count: int = 1) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    SPATIAL_CONTEXT_CUES_GENERATED.labels(outcome=str(outcome)).inc(max(0.0, float(count)))


def incr_spatial_context_live_update(*, outcome: str) -> None:
    if not PROMETHEUS_AVAILABLE:
        return
    SPATIAL_CONTEXT_LIVE_UPDATES.labels(outcome=str(outcome)).inc()
