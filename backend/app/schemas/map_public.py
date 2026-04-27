from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PublicZoneCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=3, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    lat: float = Field(ge=-90.0, le=90.0)
    lng: float = Field(ge=-180.0, le=180.0)
    radius_m: int = Field(default=150, ge=50, le=3000)
    category: str = Field(default="zone", min_length=2, max_length=50)
    tags: list[str] = Field(default_factory=list, max_length=12)
    source_note: str | None = Field(default=None, max_length=120)

    @field_validator("title", "category")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("must not be empty")
        return normalized

    @field_validator("description", "source_note")
    @classmethod
    def _strip_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None

    @field_validator("tags")
    @classmethod
    def _normalize_tags(cls, values: list[str]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for value in values:
            normalized = value.strip().lower()
            if not normalized:
                continue
            normalized = normalized[:40]
            if normalized in seen:
                continue
            seen.add(normalized)
            out.append(normalized)
        return out


class PublicZoneModerationDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["publish", "reject"]
    reason_code: str = Field(min_length=2, max_length=100)
    notes: str | None = Field(default=None, max_length=200)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)

    @field_validator("reason_code")
    @classmethod
    def _strip_reason(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not normalized:
            raise ValueError("must not be empty")
        return normalized

    @field_validator("notes")
    @classmethod
    def _strip_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None
