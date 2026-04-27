import uuid
import enum
from datetime import datetime

from geoalchemy2 import Geometry
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class UserGpsConsent(Base):
    __tablename__ = "user_gps_consent"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    private_tracking_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    public_contribution_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_version: Mapped[str] = mapped_column(String(50))
    source: Mapped[str] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
    last_enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ConsentEventV1(Base):
    __tablename__ = "consent_events_v1"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    private_tracking_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    public_contribution_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_version: Mapped[str] = mapped_column(String(50))
    source: Mapped[str] = mapped_column(String(50))
    request_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, index=True)


class GpsTelemetryRawV1(Base):
    __tablename__ = "gps_telemetry_raw_v1"
    __table_args__ = (
        UniqueConstraint(
            "pseudo_device_id",
            "recorded_at",
            "lat",
            "lng",
            "mode",
            name="uq_gps_telemetry_raw_v1_pseudo_recorded_loc_mode",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    pseudo_device_id: Mapped[str] = mapped_column(String(96), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(255), index=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    speed_kph: Mapped[float | None] = mapped_column(Float)
    heading: Mapped[float | None] = mapped_column(Float)
    accuracy_m: Mapped[float | None] = mapped_column(Float)
    mode: Mapped[str] = mapped_column(String(20), default="voiture")
    trip_hint: Mapped[str | None] = mapped_column(String(120))
    payload: Mapped[dict | None] = mapped_column(JSON)
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        index=True,
    )


class GpsTelemetryMatchedV1(Base):
    __tablename__ = "gps_telemetry_matched_v1"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    raw_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("gps_telemetry_raw_v1.id", ondelete="CASCADE"),
        unique=True,
        index=True,
    )
    segment_key: Mapped[str] = mapped_column(String(255), index=True)
    tile_key: Mapped[str] = mapped_column(String(64), index=True)
    snapped_lat: Mapped[float] = mapped_column(Float)
    snapped_lng: Mapped[float] = mapped_column(Float)
    match_confidence: Mapped[float] = mapped_column(Float)
    matched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class TripSessionV1(Base):
    __tablename__ = "trip_sessions_v1"

    trip_id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
    )
    pseudo_device_id: Mapped[str] = mapped_column(String(96), index=True)
    mode: Mapped[str] = mapped_column(String(20), default="voiture")
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    duration_s: Mapped[float] = mapped_column(Float)
    distance_m: Mapped[float] = mapped_column(Float)
    stops_count: Mapped[int] = mapped_column(Integer, default=0)
    point_count: Mapped[int] = mapped_column(Integer, default=0)
    origin_lat: Mapped[float | None] = mapped_column(Float)
    origin_lng: Mapped[float | None] = mapped_column(Float)
    destination_lat: Mapped[float | None] = mapped_column(Float)
    destination_lng: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class TripPointV1(Base):
    __tablename__ = "trip_points_v1"
    __table_args__ = (
        UniqueConstraint("trip_id", "seq", name="uq_trip_points_v1_trip_seq"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    trip_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("trip_sessions_v1.trip_id", ondelete="CASCADE"),
        index=True,
    )
    seq: Mapped[int] = mapped_column(Integer)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    raw_lat: Mapped[float] = mapped_column(Float)
    raw_lng: Mapped[float] = mapped_column(Float)
    snapped_lat: Mapped[float] = mapped_column(Float)
    snapped_lng: Mapped[float] = mapped_column(Float)
    speed_kph: Mapped[float | None] = mapped_column(Float)
    accuracy_m: Mapped[float | None] = mapped_column(Float)
    match_confidence: Mapped[float | None] = mapped_column(Float)
    segment_key: Mapped[str] = mapped_column(String(255))
    tile_key: Mapped[str] = mapped_column(String(64))


class PlaceSearchHistoryV1(Base):
    __tablename__ = "place_search_history_v1"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    query: Mapped[str] = mapped_column(String(255))
    normalized_query: Mapped[str] = mapped_column(String(255), index=True)
    place_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    result_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, index=True)


class SavedPlaceV1(Base):
    __tablename__ = "saved_places_v1"
    __table_args__ = (
        UniqueConstraint("user_id", "place_id", name="uq_saved_places_v1_user_place_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    label: Mapped[str] = mapped_column(String(120))
    place_id: Mapped[str] = mapped_column(String(120), index=True)
    place_name: Mapped[str] = mapped_column(String(500))
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    place_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    is_home: Mapped[bool] = mapped_column(Boolean, default=False)
    is_work: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )


class NavigationSessionV1(Base):
    __tablename__ = "navigation_sessions_v1"
    __table_args__ = (
        UniqueConstraint("share_token", name="uq_navigation_sessions_v1_share_token"),
    )

    session_id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    trip_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("trip_sessions_v1.trip_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    origin: Mapped[dict] = mapped_column(JSON)
    destination: Mapped[dict] = mapped_column(JSON)
    route_provider: Mapped[str] = mapped_column(String(50), default="routing_service")
    status: Mapped[str] = mapped_column(String(40), default="active", index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        index=True,
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    current_index: Mapped[int] = mapped_column(Integer, default=0)
    last_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_eta_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    reroute_count: Mapped[int] = mapped_column(Integer, default=0)
    route_mode: Mapped[str] = mapped_column(String(20), default="voiture")
    route_geometry: Mapped[list | None] = mapped_column(JSON, nullable=True)
    instructions_snapshot: Mapped[list | None] = mapped_column(JSON, nullable=True)
    instructions_version: Mapped[str] = mapped_column(String(32), default="v1_landmarks")
    instructions_source: Mapped[str] = mapped_column(String(20), default="fallback")
    route_distance_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    route_duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    context_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True, index=True)
    context_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    context_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    active_instruction_index: Mapped[int] = mapped_column(Integer, default=0)
    last_announced_instruction_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_progress_distance_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_progress_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    share_token: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    share_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    arrival_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class NavigationEventV1(Base):
    __tablename__ = "navigation_events_v1"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("navigation_sessions_v1.session_id", ondelete="CASCADE"),
        index=True,
    )
    event_type: Mapped[str] = mapped_column(String(80), index=True)
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, index=True)


class PlacesCacheV1(Base):
    __tablename__ = "places_cache_v1"

    cache_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )


class PublicMobilityTileV2(Base):
    __tablename__ = "public_mobility_tiles_v2"
    __table_args__ = (
        UniqueConstraint(
            "tile_key",
            "segment_key",
            "window_start",
            "window_minutes",
            "mode",
            name="uq_public_mobility_tiles_v2_key_window_mode",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    tile_key: Mapped[str] = mapped_column(String(64), index=True)
    segment_key: Mapped[str] = mapped_column(String(255), index=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    window_minutes: Mapped[int] = mapped_column(Integer)
    mode: Mapped[str] = mapped_column(String(20), index=True)
    point_count: Mapped[int] = mapped_column(Integer)
    contributor_count: Mapped[int] = mapped_column(Integer, default=1)
    speed_sum: Mapped[float] = mapped_column(Float, default=0.0)
    speed_samples: Mapped[int] = mapped_column(Integer, default=0)
    center_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    center_lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        index=True,
    )


class PublicZoneLabelStatus(str, enum.Enum):
    pending = "pending"
    published = "published"
    rejected = "rejected"


class PublicZoneLabelV1(Base):
    __tablename__ = "public_zone_labels_v1"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(20), default=PublicZoneLabelStatus.pending.value, index=True)
    title: Mapped[str] = mapped_column(String(120))
    slug: Mapped[str] = mapped_column(String(140), index=True)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    radius_m: Mapped[int] = mapped_column(Integer, default=150)
    category: Mapped[str] = mapped_column(String(50), default="zone")
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    source_note: Mapped[str | None] = mapped_column(String(120), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    rejection_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    geom: Mapped[object | None] = mapped_column(Geometry("POINT", srid=4326), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        index=True,
    )

    __table_args__ = (
        Index("idx_public_zone_labels_v1_geom", "geom", postgresql_using="gist"),
    )
