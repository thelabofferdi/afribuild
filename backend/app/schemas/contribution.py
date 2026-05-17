from typing import Literal

from pydantic import BaseModel, Field


class ExpressReportRequest(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    audio_url: str | None = None
    photo_url: str | None = None
    lang: str = "fon"


class ContributionCreate(BaseModel):
    title: str
    body: str
    category: str
    lat: float | None = None
    lng: float | None = None
    media_refs: list[str] = Field(default_factory=list)


class ContributionOut(BaseModel):
    id: str
    author_id: str
    title: str
    body: str
    category: str
    status: str
    lat: float | None
    lng: float | None
    media_refs: list[str]
    quality_score: float | None
    policy_score: float | None
    spam_risk: float | None
    created_at: str

    model_config = {"from_attributes": True}


class PublicContributionOut(BaseModel):
    id: str
    title: str
    body: str
    category: str
    status: str
    lat: float | None
    lng: float | None
    media_refs: list[str]
    quality_score: float | None
    policy_score: float | None
    spam_risk: float | None
    created_at: str

    model_config = {"from_attributes": True}


class ContributionStatusOut(BaseModel):
    id: str
    status: str
    is_owner: bool
    is_public: bool
    can_submit: bool
    can_view_detail: bool
    next_action: str | None = None


class VoiceReportRequest(BaseModel):
    audio_url: str
    lang: str = "fon"
    lat: float | None = None
    lng: float | None = None
    category_hint: str | None = None


class PhotoReportRequest(BaseModel):
    media_ref: str
    note: str | None = None
    lat: float | None = None
    lng: float | None = None
    category_hint: str | None = None


class GeoHint(BaseModel):
    lat: float | None = None
    lng: float | None = None


class ReportSuggestedFields(BaseModel):
    incident_type: str
    severity: str
    summary: str
    inferred_lat: float | None = None
    inferred_lng: float | None = None
    geo_hint: GeoHint = Field(default_factory=GeoHint)
    confidence_score: float
    confidence: float
    missing_fields: list[str] = Field(default_factory=list)
    provider_status: Literal["ok", "degraded", "not_used"] = "ok"


class ReportConfirmedFields(BaseModel):
    title: str | None = None
    body: str | None = None
    category: str | None = None
    lat: float | None = None
    lng: float | None = None


class ContributionDraftReportOut(BaseModel):
    contribution: ContributionOut
    suggested: ReportSuggestedFields
    confirmed: ReportConfirmedFields


class ContributeRequest(BaseModel):
    kind: Literal["text", "voice", "photo"] = "text"

    # text flow
    title: str | None = None
    body: str | None = None
    category: str | None = None
    media_refs: list[str] = Field(default_factory=list)

    # voice flow
    audio_url: str | None = None
    lang: str = "fon"

    # photo flow
    media_ref: str | None = None
    note: str | None = None

    # shared optional hints
    lat: float | None = None
    lng: float | None = None
    category_hint: str | None = None


class ContributeOut(BaseModel):
    mode: str
    contribution: ContributionOut
    suggested: ReportSuggestedFields | None = None
    confirmed: ReportConfirmedFields | None = None
    provider_status: Literal["ok", "degraded", "not_used"] | None = None
    idempotency_replayed: bool = False
