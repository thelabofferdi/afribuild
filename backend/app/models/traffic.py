import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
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


class GpsTraceRaw(Base):
    __tablename__ = "gps_traces_raw"
    __table_args__ = (
        UniqueConstraint("trace_id", "recorded_at", name="uq_gps_traces_raw_trace_recorded"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    trace_id: Mapped[str] = mapped_column(String(128), index=True)
    source: Mapped[str] = mapped_column(String(50), default="mobile_app")
    device_hash: Mapped[str | None] = mapped_column(String(128), index=True)
    mode: Mapped[str] = mapped_column(String(20), default="voiture")
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    lat: Mapped[float] = mapped_column(Float)
    lng: Mapped[float] = mapped_column(Float)
    speed_kph: Mapped[float | None] = mapped_column(Float)
    heading_deg: Mapped[float | None] = mapped_column(Float)
    accuracy_m: Mapped[float | None] = mapped_column(Float)
    payload: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class GpsTraceMatched(Base):
    __tablename__ = "gps_traces_matched"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    raw_trace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("gps_traces_raw.id", ondelete="CASCADE"),
        unique=True,
        index=True,
    )
    segment_key: Mapped[str] = mapped_column(String(255), index=True)
    snapped_lat: Mapped[float] = mapped_column(Float)
    snapped_lng: Mapped[float] = mapped_column(Float)
    distance_to_segment_m: Mapped[float] = mapped_column(Float)
    confidence_score: Mapped[float] = mapped_column(Float)
    matched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class SegmentSpeedObservation(Base):
    __tablename__ = "segment_speed_observations"
    __table_args__ = (
        UniqueConstraint(
            "segment_key",
            "bucket_start",
            "mode",
            name="uq_segment_speed_observations_key_bucket_mode",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    segment_key: Mapped[str] = mapped_column(String(255), index=True)
    bucket_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    mode: Mapped[str] = mapped_column(String(20), default="voiture")
    segment_lat: Mapped[float] = mapped_column(Float)
    segment_lng: Mapped[float] = mapped_column(Float)
    sample_count: Mapped[int] = mapped_column(Integer)
    avg_speed_kph: Mapped[float] = mapped_column(Float)
    p50_speed_kph: Mapped[float] = mapped_column(Float)
    p95_speed_kph: Mapped[float] = mapped_column(Float)
    source_count: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class IncidentEvent(Base):
    __tablename__ = "incident_events"
    __table_args__ = (
        UniqueConstraint("contribution_id", name="uq_incident_events_contribution_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    contribution_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contributions.id", ondelete="SET NULL"),
        index=True,
    )
    source: Mapped[str] = mapped_column(String(50), default="contribution")
    category: Mapped[str] = mapped_column(String(100), index=True)
    severity: Mapped[str | None] = mapped_column(String(50))
    lat: Mapped[float | None] = mapped_column(Float)
    lng: Mapped[float | None] = mapped_column(Float)
    event_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    payload: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class WeatherBucket(Base):
    __tablename__ = "weather_buckets"
    __table_args__ = (
        UniqueConstraint("bucket_start", "tile_key", name="uq_weather_buckets_start_tile"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    bucket_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    bucket_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    tile_key: Mapped[str] = mapped_column(String(64), index=True)
    source: Mapped[str] = mapped_column(String(50), default="open_meteo")
    precipitation_mm: Mapped[float | None] = mapped_column(Float)
    temperature_c: Mapped[float | None] = mapped_column(Float)
    wind_speed_kph: Mapped[float | None] = mapped_column(Float)
    quality_flag: Mapped[str] = mapped_column(String(30), default="ok")
    payload: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class TrafficTrainingDatasetV1(Base):
    __tablename__ = "traffic_training_dataset_v1"
    __table_args__ = (
        UniqueConstraint(
            "segment_key",
            "bucket_start",
            "mode",
            "feature_version",
            name="uq_traffic_training_dataset_v1_key_bucket_mode_feature",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    segment_key: Mapped[str] = mapped_column(String(255), index=True)
    bucket_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    mode: Mapped[str] = mapped_column(String(20), default="voiture")
    travel_time_sec: Mapped[float] = mapped_column(Float)
    distance_m: Mapped[float] = mapped_column(Float)
    avg_speed_kph: Mapped[float] = mapped_column(Float)
    historical_avg_speed_kph: Mapped[float | None] = mapped_column(Float)
    incident_count: Mapped[int] = mapped_column(Integer, default=0)
    precipitation_mm: Mapped[float | None] = mapped_column(Float)
    hour_of_day: Mapped[int] = mapped_column(Integer)
    day_of_week: Mapped[int] = mapped_column(Integer)
    is_weekend: Mapped[bool] = mapped_column(Boolean, default=False)
    feature_version: Mapped[str] = mapped_column(String(20), default="v1")
    label_source: Mapped[str] = mapped_column(String(50), default="segment_speed_observations")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class GeoContextCacheV1(Base):
    __tablename__ = "geo_context_cache_v1"

    tile_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    quartier: Mapped[str | None] = mapped_column(String(120))
    arrondissement: Mapped[str | None] = mapped_column(String(120))
    commune: Mapped[str | None] = mapped_column(String(120))
    road_class: Mapped[str | None] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )


class TrafficTrainingDatasetV2(Base):
    __tablename__ = "traffic_training_dataset_v2"
    __table_args__ = (
        UniqueConstraint(
            "segment_key",
            "bucket_start",
            "mode",
            "feature_version",
            "label_source",
            name="uq_traffic_training_dataset_v2_key_bucket_mode_feature_label",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    segment_key: Mapped[str] = mapped_column(String(255), index=True)
    tile_key: Mapped[str] = mapped_column(String(64), index=True)
    bucket_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    mode: Mapped[str] = mapped_column(String(20), default="voiture")
    travel_time_sec: Mapped[float] = mapped_column(Float)
    distance_m: Mapped[float] = mapped_column(Float)
    avg_speed_kph: Mapped[float] = mapped_column(Float)
    p50_speed_kph: Mapped[float] = mapped_column(Float)
    p95_speed_kph: Mapped[float] = mapped_column(Float)
    stops_count: Mapped[int] = mapped_column(Integer, default=0)
    stop_ratio: Mapped[float] = mapped_column(Float, default=0.0)
    incident_count_nearby: Mapped[int] = mapped_column(Integer, default=0)
    precipitation_mm: Mapped[float | None] = mapped_column(Float)
    gps_accuracy_m: Mapped[float | None] = mapped_column(Float)
    match_confidence: Mapped[float | None] = mapped_column(Float)
    hour_of_day: Mapped[int] = mapped_column(Integer)
    day_of_week: Mapped[int] = mapped_column(Integer)
    is_weekend: Mapped[bool] = mapped_column(Boolean, default=False)
    is_peak: Mapped[bool] = mapped_column(Boolean, default=False)
    road_class: Mapped[str | None] = mapped_column(String(50))
    quartier: Mapped[str | None] = mapped_column(String(120))
    arrondissement: Mapped[str | None] = mapped_column(String(120))
    density_bucket: Mapped[str] = mapped_column(String(20), default="low")
    feature_version: Mapped[str] = mapped_column(String(20), default="v2")
    label_source: Mapped[str] = mapped_column(String(50), default="trip_points_v1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class EtaModelRegistryV1(Base):
    __tablename__ = "eta_model_registry_v1"
    __table_args__ = (
        UniqueConstraint("model_version", name="uq_eta_model_registry_v1_model_version"),
        CheckConstraint(
            "status IN ('staging', 'canary', 'prod', 'archived')",
            name="ck_eta_model_registry_v1_status",
        ),
        Index("ix_eta_model_registry_v1_status", "status"),
        Index("ix_eta_model_registry_v1_run_id", "run_id"),
        Index("ix_eta_model_registry_v1_promoted_at", "promoted_at"),
        Index("ix_eta_model_registry_v1_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    model_version: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    artifact_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    metrics_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    feature_version: Mapped[str] = mapped_column(String(20), nullable=False)
    run_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    promoted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    supersedes_version: Mapped[str | None] = mapped_column(String(80), nullable=True)
    rollback_target_version: Mapped[str | None] = mapped_column(String(80), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False,
    )
