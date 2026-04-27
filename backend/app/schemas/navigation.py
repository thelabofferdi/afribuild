from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field


class NavigationManeuverPoint(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class NavigationStartRequest(BaseModel):
    origin: NavigationManeuverPoint
    destination: NavigationManeuverPoint
    mode: Literal["moto", "voiture", "pieton"] = "voiture"
    route_options: dict | None = None
    trip_id: uuid.UUID | None = None


class NavigationPositionRequest(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    speed_kph: float | None = Field(default=None, ge=0, le=300)
    heading_deg: float | None = Field(default=None, ge=0, le=360)


class NavigationLandmark(BaseModel):
    place_id: str
    name: str
    category: str | None = None
    distance_m: float
    side: Literal["left", "right", "ahead", "unknown"] = "unknown"
    confidence: float = Field(ge=0.0, le=1.0)


class NavigationInstruction(BaseModel):
    index: int = Field(ge=0)
    leg_index: int = Field(ge=0)
    step_index: int = Field(ge=0)
    maneuver_type: str
    modifier: str | None = None
    distance_m: float = Field(ge=0.0)
    duration_s: float = Field(ge=0.0)
    street_name: str | None = None
    destination_hint: str | None = None
    geometry_index_start: int = Field(ge=0)
    geometry_index_end: int = Field(ge=0)
    trigger_distance_m: float = Field(ge=0.0)
    cumulative_distance_m: float = Field(default=0.0, ge=0.0)
    instruction_text: str
    speech_text: str
    confidence: Literal["high", "medium", "low"] = "medium"
    maneuver_point: NavigationManeuverPoint
    landmark: NavigationLandmark | None = None


class NavigationInstructionsOut(BaseModel):
    items: list[NavigationInstruction] = Field(default_factory=list)
    version: str = "v1_landmarks"
    source: Literal["provider", "fallback"] = "fallback"
    confidence_summary: dict[str, int] = Field(default_factory=dict)
