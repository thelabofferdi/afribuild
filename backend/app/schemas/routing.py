from typing import Literal

from pydantic import BaseModel, Field


class RoutingPoint(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class RoutingOptions(BaseModel):
    alternatives: int = Field(default=3, ge=1, le=3)
    avoid_categories: list[str] = Field(default_factory=list)
    prefer_fastest: bool = True


class RoutingComputeRequest(BaseModel):
    origin: RoutingPoint
    destination: RoutingPoint
    mode: Literal["moto", "voiture", "pieton"] = "voiture"
    options: RoutingOptions = Field(default_factory=RoutingOptions)


class RouteGuidancePoint(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class RouteGuidanceStep(BaseModel):
    index: int = Field(ge=0)
    step_index: int = Field(ge=0)
    maneuver_type: str
    distance_m: float = Field(ge=0.0)
    duration_s: float = Field(ge=0.0)
    street_name: str | None = None
    geometry_index_start: int = Field(ge=0)
    geometry_index_end: int = Field(ge=0)
    trigger_distance_m: float = Field(ge=0.0)
    instruction_text: str
    speech_text: str
    maneuver_point: RouteGuidancePoint | None = None


class RouteAlternative(BaseModel):
    rank: int
    provider: str
    geometry: list[list[float]]
    distance_m: float
    duration_s: float
    score: float
    confidence_score: float
    penalty_reasons: list[str]
    guidance_steps: list[RouteGuidanceStep] = Field(default_factory=list)


class RoutingComputeOut(BaseModel):
    alternatives: list[RouteAlternative]
    cached: bool
    ranking_version: str = "v1_signals"


class TrafficPredictRequest(BaseModel):
    origin: RoutingPoint
    destination: RoutingPoint
    mode: Literal["moto", "voiture", "pieton"] = "voiture"
    departure_time: str | None = None
    include_alternatives: bool = False


class TrafficPredictionOut(BaseModel):
    mode: str
    predicted_travel_time_sec: float
    confidence_score: float
    model_version: str
    fallback_used: bool = False
    traffic_level: str
    factors: dict
    shadow: dict | None = None
    alternatives: list[RouteAlternative] = Field(default_factory=list)
