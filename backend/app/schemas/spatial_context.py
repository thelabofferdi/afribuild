from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.routing import RoutingPoint


class ContextPrewarmRequest(BaseModel):
    origin: RoutingPoint | None = None
    destination: RoutingPoint | None = None
    mode: Literal["moto", "voiture", "pieton"] = "voiture"
    session_id: uuid.UUID | None = None
    corridor_radius_m: int | None = Field(default=None, ge=30, le=1000)


class ContextPrewarmOut(BaseModel):
    context_id: uuid.UUID
    route_hash: str
    status: str
    cached: bool
    mode: str
    expires_at: datetime


class ContextFeature(BaseModel):
    feature_ref: str
    name: str
    category: str
    side: str | None = None
    distance_to_route_m: float
    distance_to_anchor_m: float
    score: float


class ContextSegment(BaseModel):
    segment_index: int
    geometry_index_start: int
    geometry_index_end: int
    maneuver_type: str | None = None
    distance_m: float
    duration_s: float
    anchor_lat: float
    anchor_lng: float
    features: list[ContextFeature] = Field(default_factory=list)


class RouteContextOut(BaseModel):
    context_id: uuid.UUID
    route_hash: str
    status: str
    mode: str
    source: str
    corridor_radius_m: int
    origin: dict
    destination: dict
    geometry: list[list[float]]
    segments: list[ContextSegment] = Field(default_factory=list)
    generated_at: datetime
    cached: bool = False
    version: str = "v1"


class NavigationCue(BaseModel):
    cue_index: int
    cue_type: str
    segment_index: int
    instruction_text: str
    speech_text: str | None = None
    maneuver_point: dict[str, float]
    trigger_distance_m: float
    confidence: float
    landmark: dict | None = None
    source: str = "deterministic_v1"


class NavigationCuesOut(BaseModel):
    context_id: uuid.UUID
    items: list[NavigationCue] = Field(default_factory=list)
    version: str = "v1"
    source: str = "deterministic_v1"
    cached: bool = False


class LiveContextDeltaOut(BaseModel):
    type: str = "navigation_context"
    session_id: uuid.UUID
    context_id: uuid.UUID
    active_cue_index: int
    active_segment_index: int
    should_announce: bool
    off_route: bool
    off_route_distance_m: float | None = None
    next_cues: list[NavigationCue] = Field(default_factory=list)
    generated_at: datetime
