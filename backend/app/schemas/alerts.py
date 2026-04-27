from pydantic import BaseModel, Field


class AlertSubscriptionCreate(BaseModel):
    center_lat: float = Field(ge=-90, le=90)
    center_lng: float = Field(ge=-180, le=180)
    radius_m: float = Field(default=5000, gt=0, le=50000)
    categories: list[str] = Field(default_factory=list)
    transport_mode: str | None = None


class AlertSubscriptionOut(BaseModel):
    id: str
    user_id: str
    center_lat: float
    center_lng: float
    radius_m: float
    categories: list[str]
    transport_mode: str | None
    is_active: bool
    created_at: str


class AlertEventOut(BaseModel):
    id: str
    contribution_id: str | None
    source: str
    category: str | None
    severity: str | None
    lat: float | None
    lng: float | None
    payload: dict
    created_at: str
