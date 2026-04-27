from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class GpsConsentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    consent_version: str = Field(min_length=1, max_length=50)
    source: str = Field(min_length=1, max_length=50)

    @field_validator("consent_version", "source")
    @classmethod
    def _strip_non_empty(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("must not be empty")
        return normalized


class GpsConsentOut(BaseModel):
    enabled: bool
    private_tracking_enabled: bool = False
    public_contribution_enabled: bool = False
    consent_version: str | None = None
    source: str | None = None
    updated_at: str | None = None
    last_enabled_at: str | None = None
    last_disabled_at: str | None = None


class PrivacyModesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    private_tracking_enabled: bool
    public_contribution_enabled: bool
    consent_version: str = Field(min_length=1, max_length=50)
    source: str = Field(min_length=1, max_length=50)

    @field_validator("consent_version", "source")
    @classmethod
    def _strip_mode_values(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("must not be empty")
        return normalized


class PrivacyModesOut(BaseModel):
    private_tracking_enabled: bool
    public_contribution_enabled: bool
    consent_version: str | None = None
    source: str | None = None
    updated_at: str | None = None
    private_last_enabled_at: str | None = None
    private_last_disabled_at: str | None = None


class GpsTelemetryPointIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recorded_at: datetime
    lat: float = Field(ge=-90.0, le=90.0)
    lng: float = Field(ge=-180.0, le=180.0)
    speed_kph: float | None = Field(default=None, ge=0.0, le=300.0)
    heading: float | None = Field(default=None, ge=0.0, le=360.0)
    accuracy_m: float | None = Field(default=None, ge=0.0, le=500.0)
    mode: Literal["moto", "voiture", "pieton"] = "voiture"
    trip_hint: str | None = Field(default=None, min_length=1, max_length=120)

    @field_validator("recorded_at")
    @classmethod
    def _ensure_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @field_validator("trip_hint")
    @classmethod
    def _strip_trip_hint(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None


class GpsTelemetryBatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    points: list[GpsTelemetryPointIn] = Field(min_length=1, max_length=200)


class GpsTelemetryBatchOut(BaseModel):
    accepted_count: int
    rejected_count: int
    rejection_reasons: dict[str, int] = Field(default_factory=dict)
    batch_size: int
    idempotency_replayed: bool = False
