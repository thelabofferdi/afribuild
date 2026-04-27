import asyncio
import json
import uuid

import asyncpg

from app.core.config import settings
from tests.utils import auth_headers, login_user, register_user


def _seed_corridor_osm_feature(*, osm_id: int, name: str, layer: str, amenity: str, lat: float, lng: float) -> None:
    async def _seed() -> None:
        dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(dsn)
        try:
            await conn.execute(
                """
                INSERT INTO osm_features (
                    id,
                    osm_id,
                    osm_type,
                    layer,
                    name,
                    tags,
                    geom,
                    source_attribution,
                    imported_at
                ) VALUES (
                    $1,
                    $2,
                    $3,
                    $4,
                    $5,
                    $6::jsonb,
                    ST_SetSRID(ST_MakePoint($7, $8), 4326),
                    $9,
                    timezone('utc', now())
                )
                ON CONFLICT (osm_id) DO UPDATE SET
                    name = EXCLUDED.name,
                    layer = EXCLUDED.layer,
                    tags = EXCLUDED.tags,
                    geom = EXCLUDED.geom
                """,
                uuid.uuid4(),
                osm_id,
                "node",
                layer,
                name,
                json.dumps({"name": name, "amenity": amenity}),
                lng,
                lat,
                "© OpenStreetMap contributors (ODbL)",
            )
        finally:
            await conn.close()

    asyncio.run(_seed())


def test_routing_preview_returns_compact_summary_and_alternatives(client):
    register_user(client, email="preview-user@example.com", password="Password123")
    tokens = login_user(client, email="preview-user@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    _seed_corridor_osm_feature(
        osm_id=3101,
        name="Pharmacie Corridor",
        layer="poi",
        amenity="pharmacy",
        lat=6.372,
        lng=2.432,
    )
    _seed_corridor_osm_feature(
        osm_id=3102,
        name="Bank Corridor",
        layer="poi",
        amenity="bank",
        lat=6.374,
        lng=2.434,
    )

    response = client.post(
        "/v1/routing/preview",
        headers=headers,
        json={
            "origin": {"lat": 6.37, "lng": 2.43},
            "destination": {"lat": 6.38, "lng": 2.44},
            "mode": "pieton",
            "options": {"alternatives": 2, "avoid_categories": [], "prefer_fastest": True},
            "include_corridor_pois": True,
            "corridor_radius_m": 180,
            "poi_limit": 5,
            "landmarks_limit": 3,
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]

    assert payload["mode"] == "pieton"
    assert payload["summary"]["duration_label"]
    assert payload["summary"]["distance_label"]
    assert payload["meta"]["pedestrian_optimized"] is True

    alternatives = payload["alternatives"]
    assert alternatives
    assert len(alternatives) <= 3
    assert alternatives[0]["primary"] is True
    assert "badge" in alternatives[0]
    assert "duration_delta_label" in alternatives[0]
    assert "distance_delta_label" in alternatives[0]

    assert "route_landmarks" in payload
    assert "useful_pois" in payload
    assert payload["risk_summary"]["level"] in {"low", "medium", "high"}


def test_routing_corridor_places_returns_useful_pois(client):
    register_user(client, email="corridor-user@example.com", password="Password123")
    tokens = login_user(client, email="corridor-user@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    _seed_corridor_osm_feature(
        osm_id=3201,
        name="Hospital Corridor",
        layer="poi",
        amenity="hospital",
        lat=6.371,
        lng=2.431,
    )
    _seed_corridor_osm_feature(
        osm_id=3202,
        name="Fuel Corridor",
        layer="poi",
        amenity="fuel",
        lat=6.376,
        lng=2.436,
    )

    response = client.post(
        "/v1/routing/corridor-places",
        headers=headers,
        json={
            "geometry": [[2.43, 6.37], [2.435, 6.375], [2.44, 6.38]],
            "radius_m": 220,
            "categories": ["hospital", "fuel", "poi"],
            "limit": 10,
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]

    assert payload["items"]
    first = payload["items"][0]
    assert "distance_to_route_m" in first
    assert "distance_along_route_m" in first
    assert "reference_images_available" in first
    assert payload["meta"]["count"] >= 1
