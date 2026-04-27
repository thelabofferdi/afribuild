from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.routing import RoutingOptions, RoutingPoint


class RoutingPreviewRequest(BaseModel):
    origin: RoutingPoint
    destination: RoutingPoint
    mode: Literal["moto", "voiture", "pieton"] = "voiture"
    options: RoutingOptions = Field(default_factory=RoutingOptions)
    include_corridor_pois: bool = True
    corridor_radius_m: int = Field(default=120, ge=30, le=1000)
    poi_categories: list[str] = Field(default_factory=list)
    poi_limit: int = Field(default=8, ge=1, le=30)
    landmarks_limit: int = Field(default=3, ge=0, le=10)


class RoutingPreviewLandmark(BaseModel):
    place_id: str
    name: str
    category: str | None = None
    distance_to_route_m: float
    confidence: float = Field(ge=0.0, le=1.0)


class RoutingPreviewPoi(BaseModel):
    place_id: str
    name: str
    category: str
    lat: float
    lng: float
    distance_to_route_m: float
    distance_along_route_m: float
    reference_images_available: bool


class RoutingPreviewAlternative(BaseModel):
    rank: int
    primary: bool
    provider: str
    geometry: list[list[float]]
    distance_m: float
    duration_s: float
    duration_delta_sec: float
    distance_delta_m: float
    duration_delta_label: str
    distance_delta_label: str
    score: float
    confidence_score: float
    badge: str
    penalty_reasons: list[str] = Field(default_factory=list)
    landmarks_preview: list[RoutingPreviewLandmark] = Field(default_factory=list)


class RoutingPreviewSummary(BaseModel):
    duration_s: float
    distance_m: float
    duration_label: str
    distance_label: str
    route_label: str


class RoutingRiskSummary(BaseModel):
    level: Literal["low", "medium", "high"]
    notes: list[str] = Field(default_factory=list)
    incident_count_proxy: int = 0


class RoutingPreviewMeta(BaseModel):
    cached: bool
    ranking_version: str = "v1_signals"
    pedestrian_optimized: bool


class RoutingPreviewOut(BaseModel):
    mode: str
    selected_rank: int
    summary: RoutingPreviewSummary
    alternatives: list[RoutingPreviewAlternative]
    route_landmarks: list[RoutingPreviewLandmark] = Field(default_factory=list)
    useful_pois: list[RoutingPreviewPoi] = Field(default_factory=list)
    risk_summary: RoutingRiskSummary
    meta: RoutingPreviewMeta


class RoutingCorridorPlacesRequest(BaseModel):
    geometry: list[list[float]]
    radius_m: int = Field(default=120, ge=30, le=1000)
    categories: list[str] = Field(default_factory=list)
    limit: int = Field(default=10, ge=1, le=50)


class RoutingCorridorPlacesOut(BaseModel):
    items: list[RoutingPreviewPoi] = Field(default_factory=list)
    meta: dict[str, object] = Field(default_factory=dict)
