import uuid
from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class RouteContextV1(Base):
    __tablename__ = "route_contexts_v1"

    context_id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    route_hash: Mapped[str] = mapped_column(String(128), index=True)
    session_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True, index=True)
    mode: Mapped[str] = mapped_column(String(20), default="voiture", index=True)
    origin: Mapped[dict] = mapped_column(JSON)
    destination: Mapped[dict] = mapped_column(JSON)
    geometry: Mapped[list] = mapped_column(JSON)
    corridor_radius_m: Mapped[int] = mapped_column(Integer, default=90)
    status: Mapped[str] = mapped_column(String(20), default="ready", index=True)
    source: Mapped[str] = mapped_column(String(40), default="routing_compute")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        index=True,
    )


class RouteContextSegmentV1(Base):
    __tablename__ = "route_context_segments_v1"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    context_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("route_contexts_v1.context_id", ondelete="CASCADE"),
        index=True,
    )
    segment_index: Mapped[int] = mapped_column(Integer)
    geometry_index_start: Mapped[int] = mapped_column(Integer)
    geometry_index_end: Mapped[int] = mapped_column(Integer)
    maneuver_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    distance_m: Mapped[float] = mapped_column(Float, default=0.0)
    duration_s: Mapped[float] = mapped_column(Float, default=0.0)
    anchor_lat: Mapped[float] = mapped_column(Float)
    anchor_lng: Mapped[float] = mapped_column(Float)

    __table_args__ = (
        Index("ix_route_context_segments_v1_context_segment", "context_id", "segment_index"),
    )


class RouteContextFeatureV1(Base):
    __tablename__ = "route_context_features_v1"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    context_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("route_contexts_v1.context_id", ondelete="CASCADE"),
        index=True,
    )
    segment_index: Mapped[int] = mapped_column(Integer)
    feature_ref: Mapped[str] = mapped_column(String(120), index=True)
    feature_name: Mapped[str] = mapped_column(String(500))
    feature_category: Mapped[str] = mapped_column(String(80), index=True)
    side: Mapped[str | None] = mapped_column(String(20), nullable=True)
    distance_to_route_m: Mapped[float] = mapped_column(Float, default=0.0)
    distance_to_anchor_m: Mapped[float] = mapped_column(Float, default=0.0)
    distance_along_route_m: Mapped[float] = mapped_column(Float, default=0.0)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    __table_args__ = (
        Index("ix_route_context_features_v1_context_segment", "context_id", "segment_index"),
    )


class NavigationCueV1(Base):
    __tablename__ = "navigation_cues_v1"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    context_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("route_contexts_v1.context_id", ondelete="CASCADE"),
        index=True,
    )
    segment_index: Mapped[int] = mapped_column(Integer)
    cue_index: Mapped[int] = mapped_column(Integer)
    cue_type: Mapped[str] = mapped_column(String(40))
    text: Mapped[str] = mapped_column(String(500))
    speech_text: Mapped[str | None] = mapped_column(String(500), nullable=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    trigger_distance_m: Mapped[float] = mapped_column(Float, default=0.0)
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)

    __table_args__ = (
        Index("ix_navigation_cues_v1_context_cue", "context_id", "cue_index"),
    )
