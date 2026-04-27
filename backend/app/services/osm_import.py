#!/usr/bin/env python3
"""
Import OSM data for Cotonou into PostGIS.
Usage: python -m app.services.osm_import
Attribution: © OpenStreetMap contributors (ODbL) — https://www.openstreetmap.org/copyright
"""
import asyncio
import uuid
import httpx
from sqlalchemy import text
from app.db.session import engine, AsyncSessionLocal
from app.models.osm import OsmFeature

OVERPASS_URL = "https://overpass-api.de/api/interpreter"

# Cotonou bounding box: south, west, north, east
COTONOU_BBOX = "6.3,2.3,6.42,2.45"

def build_queries(bbox: str) -> dict[str, str]:
    return {
        "road": f"""
            [out:json][timeout:60];
            way["highway"]({bbox});
            out geom;
        """,
        "poi": f"""
            [out:json][timeout:60];
            node["amenity"]({bbox});
            out body;
        """,
        "admin": f"""
            [out:json][timeout:60];
            relation["boundary"="administrative"]({bbox});
            out geom;
        """,
    }


def _way_to_linestring(geometry: list[dict]) -> str:
    coords = " ".join(f"{p['lon']} {p['lat']}" for p in geometry)
    return f"SRID=4326;LINESTRING({coords})"


def _node_to_point(lat: float, lon: float) -> str:
    return f"SRID=4326;POINT({lon} {lat})"


async def fetch_layer(layer: str, query: str) -> list[OsmFeature]:
    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(OVERPASS_URL, data={"data": query})
        resp.raise_for_status()
        elements = resp.json().get("elements", [])

    features = []
    for el in elements:
        osm_type = el.get("type")
        osm_id = el.get("id")
        tags = el.get("tags", {})

        if osm_type == "way" and "geometry" in el:
            geom = _way_to_linestring(el["geometry"])
        elif osm_type == "node":
            geom = _node_to_point(el["lat"], el["lon"])
        else:
            continue  # skip relations without full geometry for MVP

        features.append(OsmFeature(
            id=uuid.uuid4(),
            osm_id=osm_id,
            osm_type=osm_type,
            layer=layer,
            name=tags.get("name"),
            tags=tags,
            geom=geom,
        ))
    return features


async def run_import(bbox: str = COTONOU_BBOX):
    queries = build_queries(bbox)

    # Ensure PostGIS extension
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))

    # Ensure OSM table and indexes exist (idempotent).
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS osm_features (
                    id UUID PRIMARY KEY,
                    osm_id BIGINT UNIQUE NOT NULL,
                    osm_type VARCHAR(20) NOT NULL,
                    layer VARCHAR(50) NOT NULL,
                    name VARCHAR(500),
                    tags JSON NOT NULL DEFAULT '{}'::json,
                    geom geometry(GEOMETRY, 4326) NOT NULL,
                    source_attribution VARCHAR(255) NOT NULL DEFAULT '© OpenStreetMap contributors (ODbL)',
                    imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
        )
        await conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_osm_features_osm_id ON osm_features (osm_id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_osm_features_layer ON osm_features (layer)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_osm_features_geom ON osm_features USING gist (geom)"))

    async with AsyncSessionLocal() as db:
        for layer, query in queries.items():
            print(f"Fetching {layer}...")
            features = await fetch_layer(layer, query)
            print(f"  → {len(features)} features")
            for feat in features:
                # upsert by osm_id
                existing = await db.execute(
                    text("SELECT id FROM osm_features WHERE osm_id = :oid"),
                    {"oid": feat.osm_id},
                )
                if existing.scalar_one_or_none():
                    continue
                db.add(feat)
            await db.commit()
            print(f"  ✓ {layer} imported")

    print("OSM import complete. Attribution: © OpenStreetMap contributors (ODbL)")


if __name__ == "__main__":
    asyncio.run(run_import())
