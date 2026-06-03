from datetime import datetime
import uuid

from geoalchemy2 import Geometry
from sqlalchemy import BigInteger, DateTime, Index, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class OsmFeature(Base):
    """Stores OSM features (roads, POIs, admin boundaries) imported into PostGIS."""
    __tablename__ = "osm_features"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    osm_id: Mapped[int] = mapped_column(BigInteger, index=True, unique=True)
    osm_type: Mapped[str] = mapped_column(String(20))   # node | way | relation
    layer: Mapped[str] = mapped_column(String(50), index=True)  # road | poi | admin
    name: Mapped[str | None] = mapped_column(String(500))
    tags: Mapped[dict] = mapped_column(JSONB, default=dict)
    geom = mapped_column(Geometry(geometry_type="GEOMETRY", srid=4326), nullable=False)
    source_attribution: Mapped[str] = mapped_column(
        String(255), default="© OpenStreetMap contributors (ODbL)"
    )
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)

    __table_args__ = (
        Index("idx_osm_features_geom", "geom", postgresql_using="gist"),
    )
