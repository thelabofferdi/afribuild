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


class RouteAlternative(BaseModel):
    rank: int
    provider: str
    geometry: list[list[float]]
    distance_m: float
    duration_s: float
    score: float
    confidence_score: float
    penalty_reasons: list[str]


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
