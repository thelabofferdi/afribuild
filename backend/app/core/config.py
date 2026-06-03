from dataclasses import dataclass

from pydantic_settings import BaseSettings, SettingsConfigDict


@dataclass(frozen=True, slots=True)
class RoutingConfig:
    provider_url: str
    provider_timeout_seconds: float
    cache_ttl_seconds: int
    incident_lookback_hours: int
    bbox_margin_degrees: float


@dataclass(frozen=True, slots=True)
class SpatialContextConfig:
    enabled: bool
    version: str
    cache_ttl_seconds: int
    corridor_radius_m: int
    max_features: int
    max_segments: int
    prewarm_ahead_segments: int
    cue_min_confidence: float
    live_ws_poll_seconds: float


@dataclass(frozen=True, slots=True)
class MapPublicConfig:
    cache_ttl_seconds: int
    heat_max_points: int
    gps_public_k_anonymity_min: int
    gps_public_min_contributors: int
    gps_public_min_window_minutes: int


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    APP_ENV: str = "development"
    SECRET_KEY: str = "change-me-in-production"
    AUTH_PROVIDER: str = "local"
    AUTH_LOCAL_ENABLED: bool = True
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # Supabase Auth
    SUPABASE_URL: str = ""
    SUPABASE_ANON_KEY: str = ""
    SUPABASE_SERVICE_ROLE_KEY: str = ""
    SUPABASE_JWT_SECRET: str = ""  # Project Settings → API → JWT Secret
    SUPABASE_JWT_AUDIENCE: str = "authenticated"
    SUPABASE_HTTP_TIMEOUT_SECONDS: float = 5.0
    SUPABASE_EMAIL_REDIRECT_TO: str = "afribuildmobile://sign-in"
    SUPABASE_PASSWORD_RESET_REDIRECT_TO: str = "afribuildmobile://sign-in"

    # SentDM SMS Service
    SENTDM_API_KEY: str = ""
    SENTDM_OTP_TEMPLATE_ID: str = "10d6bd40-ff15-4187-93cf-125a765d8107"  # Default OTP template
    SENTDM_ENABLED: bool = True

    DATABASE_URL: str = "postgresql+asyncpg://user:password@localhost:5432/afribuild"
    REDIS_URL: str = "redis://localhost:6379/0"
    AUTH_MAX_FAILED_ATTEMPTS: int = 5
    AUTH_FAILED_ATTEMPTS_TTL_SECONDS: int = 900
    AUTH_REDIS_FAIL_MESSAGE: str = "Authentication temporarily unavailable, retry later"

    HEALTHCHECK_TIMEOUT_SECONDS: float = 1.5

    ROUTING_PROVIDER_URL: str = "https://router.project-osrm.org"
    ROUTING_PROVIDER_TIMEOUT_SECONDS: float = 1.5
    ROUTING_CACHE_TTL_SECONDS: int = 120
    ROUTING_INCIDENT_LOOKBACK_HOURS: int = 24
    ROUTING_BBOX_MARGIN_DEGREES: float = 0.03
    NAV_GUIDANCE_PROVIDER_STEPS_ENABLED: bool = True
    NAV_GUIDANCE_LANDMARKS_ENABLED: bool = True
    NAV_GUIDANCE_LANDMARK_RADIUS_M: int = 80
    NAV_GUIDANCE_MIN_LANDMARK_CONFIDENCE: float = 0.7
    NAV_GUIDANCE_PREANNOUNCE_DISTANCE_M_DRIVING: int = 280
    NAV_GUIDANCE_PREANNOUNCE_DISTANCE_M_WALKING: int = 90
    NAV_GUIDANCE_FINAL_ANNOUNCE_DISTANCE_M: int = 25
    NAV_GUIDANCE_PROGRESS_COOLDOWN_SECONDS: int = 8
    PLACE_IMAGES_ENABLE_ONLINE_FETCH: bool = True
    PLACE_IMAGES_MAX_RESULTS: int = 8
    PLACE_IMAGES_MIN_REQUIRED: int = 3
    PLACE_IMAGES_FETCH_TIMEOUT_SECONDS: float = 6.0

    ALERTS_WS_POLL_INTERVAL_SECONDS: float = 1.0
    PARTNER_API_KEYS: str = ""
    PARTNER_DAILY_QUOTA: int = 1000

    CORS_ALLOW_ORIGINS: list[str] = [
        "http://localhost:19006",
        "http://127.0.0.1:19006",
        "http://localhost:8081",
        "http://127.0.0.1:8081",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
    CORS_ALLOW_CREDENTIALS: bool = True
    CORS_ALLOW_METHODS: list[str] = ["*"]
    CORS_ALLOW_HEADERS: list[str] = ["*"]
    CORS_EXPOSE_HEADERS: list[str] = ["X-Request-Id"]

    MAX_REQUEST_BODY_BYTES: int = 10 * 1024 * 1024  # 10MB

    S3_ENDPOINT_URL: str = "http://localhost:9000"
    S3_PUBLIC_ENDPOINT_URL: str = ""
    S3_BUCKET: str = "afribuild-media"
    S3_ACCESS_KEY: str = "minioadmin"
    S3_SECRET_KEY: str = "minioadmin"

    AI_API_KEY: str = ""
    AI_API_BASE_URL: str = "https://build.lewisnote.com/v1"
    AI_DEFAULT_MODEL: str = "gpt-5.4-nano"
    AI_HTTP_TIMEOUT_SECONDS: float = 30.0
    AI_MAX_RETRIES: int = 2
    AI_RETRY_BACKOFF_SECONDS: float = 0.4

    TRAFFIC_MODEL_ENABLED: bool = True
    TRAFFIC_MODEL_SHADOW_MODE: bool = True
    TRAFFIC_MODEL_CANARY_ENABLED: bool = False
    TRAFFIC_MODEL_CANARY_PERCENT: float = 0.0
    TRAFFIC_MODEL_CANARY_SALT: str = ""
    TRAFFIC_MODEL_CANARY_HASH_HEADER: str = "X-Canary-Key"
    TRAFFIC_MODEL_CANARY_ALLOW_ANONYMOUS: bool = True
    TRAFFIC_MODEL_ARTIFACT_PATH: str = ".artifacts/models/eta_model_v1.json"
    TRAFFIC_MODEL_MIN_CONFIDENCE: float = 0.35
    TRAFFIC_MODEL_ONLINE_METRICS_TTL_SECONDS: int = 21600
    RISK_ZONE_CACHE_TTL_SECONDS: int = 180
    MAP_HEAT_CACHE_TTL_SECONDS: int = 180
    MAP_HEAT_MAX_POINTS: int = 30000

    CONTRIBUTION_PUBLIC_TTL_HOURS: int = 24

    GPS_PUBLIC_K_ANONYMITY_MIN: int = 5
    GPS_PUBLIC_MIN_CONTRIBUTORS: int = 1
    GPS_PUBLIC_MIN_WINDOW_MINUTES: int = 15
    GPS_PSEUDO_ROTATION_HOURS: int = 24
    GPS_RAW_RETENTION_DAYS: int = 30
    GPS_BATCH_MAX_POINTS: int = 200
    GPS_MAX_ACCURACY_M: float = 100.0
    GPS_IDEMPOTENCY_TTL_HOURS: int = 24

    # OTP / Email verification
    OTP_LENGTH: int = 6
    OTP_TTL_SECONDS: int = 600          # 10 minutes
    OTP_MAX_ATTEMPTS: int = 5           # tentatives de vérification par code
    OTP_RESEND_COOLDOWN_SECONDS: int = 60

    # Email (SMTP) — laisser vide en dev pour logger le code dans la console
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "noreply@afribuild.app"
    SMTP_TLS: bool = True

    GPS_AGG_WINDOW_MINUTES: int = 60
    GPS_AGG_BATCH_LIMIT: int = 10_000

    NAV_AUTO_REROUTE_ENABLED: bool = True

    SPATIAL_CONTEXT_ENGINE_ENABLED: bool = False
    SPATIAL_CONTEXT_ENGINE_VERSION: str = "v1"
    SPATIAL_CONTEXT_CACHE_TTL_SECONDS: int = 300
    SPATIAL_CONTEXT_CORRIDOR_RADIUS_M: int = 90
    SPATIAL_CONTEXT_MAX_FEATURES: int = 8
    SPATIAL_CONTEXT_MAX_SEGMENTS: int = 120
    SPATIAL_CONTEXT_PREWARM_AHEAD_SEGMENTS: int = 4
    SPATIAL_CONTEXT_CUE_MIN_CONFIDENCE: float = 0.5
    SPATIAL_CONTEXT_LIVE_WS_POLL_SECONDS: float = 1.0

    ZONE_AI_SUGGESTION_ENABLED: bool = True

    AI_VISION_MODEL: str = "gpt-5.4-mini"
    AI_LLM_TRAFFIC_MODEL: str = "kimi-k2.5"

    OPENWEATHERMAP_API_KEY: str = ""
    OPENWEATHERMAP_TIMEOUT_SECONDS: float = 3.0
    WEATHER_CACHE_TTL_SECONDS: int = 600

    @property
    def routing(self) -> RoutingConfig:
        return RoutingConfig(
            provider_url=self.ROUTING_PROVIDER_URL,
            provider_timeout_seconds=self.ROUTING_PROVIDER_TIMEOUT_SECONDS,
            cache_ttl_seconds=self.ROUTING_CACHE_TTL_SECONDS,
            incident_lookback_hours=self.ROUTING_INCIDENT_LOOKBACK_HOURS,
            bbox_margin_degrees=self.ROUTING_BBOX_MARGIN_DEGREES,
        )

    @property
    def spatial_context(self) -> SpatialContextConfig:
        return SpatialContextConfig(
            enabled=self.SPATIAL_CONTEXT_ENGINE_ENABLED,
            version=self.SPATIAL_CONTEXT_ENGINE_VERSION,
            cache_ttl_seconds=self.SPATIAL_CONTEXT_CACHE_TTL_SECONDS,
            corridor_radius_m=self.SPATIAL_CONTEXT_CORRIDOR_RADIUS_M,
            max_features=self.SPATIAL_CONTEXT_MAX_FEATURES,
            max_segments=self.SPATIAL_CONTEXT_MAX_SEGMENTS,
            prewarm_ahead_segments=self.SPATIAL_CONTEXT_PREWARM_AHEAD_SEGMENTS,
            cue_min_confidence=self.SPATIAL_CONTEXT_CUE_MIN_CONFIDENCE,
            live_ws_poll_seconds=self.SPATIAL_CONTEXT_LIVE_WS_POLL_SECONDS,
        )

    @property
    def map_public(self) -> MapPublicConfig:
        return MapPublicConfig(
            cache_ttl_seconds=self.MAP_HEAT_CACHE_TTL_SECONDS,
            heat_max_points=self.MAP_HEAT_MAX_POINTS,
            gps_public_k_anonymity_min=self.GPS_PUBLIC_K_ANONYMITY_MIN,
            gps_public_min_contributors=self.GPS_PUBLIC_MIN_CONTRIBUTORS,
            gps_public_min_window_minutes=self.GPS_PUBLIC_MIN_WINDOW_MINUTES,
        )


settings = Settings()
