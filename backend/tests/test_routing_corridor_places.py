import asyncio
import json
import uuid

import asyncpg

from app.core.config import settings
from tests.utils import auth_headers, login_user, register_user


def _seed_corridor_feature(*, osm_id: int, name: str, amenity: str, lat: float, lng: float) -> None:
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
                "poi",
                name,
                json.dumps({"name": name, "amenity": amenity}),
                lng,
                lat,
                "© OpenStreetMap contributors (ODbL)",
            )
        finally:
            await conn.close()

    asyncio.run(_seed())


def test_routing_corridor_places_contract_and_filtering(client):
    register_user(client, email="corridor-contract@example.com", password="Password123")
    tokens = login_user(client, email="corridor-contract@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    _seed_corridor_feature(osm_id=5101, name="Hopital Route", amenity="hospital", lat=6.371, lng=2.431)
    _seed_corridor_feature(osm_id=5102, name="Station Route", amenity="fuel", lat=6.376, lng=2.436)
    _seed_corridor_feature(osm_id=5103, name="Banque Route", amenity="bank", lat=6.379, lng=2.439)

    response = client.post(
        "/v1/routing/corridor-places",
        headers=headers,
        json={
            "geometry": [[2.43, 6.37], [2.435, 6.375], [2.44, 6.38]],
            "radius_m": 220,
            "categories": ["hospital", "fuel"],
            "limit": 10,
        },
    )
    assert response.status_code == 200, response.text

    payload = response.json()["data"]
    assert {"items", "meta"}.issubset(payload.keys())
    assert payload["meta"]["radius_m"] == 220
    assert set(payload["meta"]["categories"]) == {"fuel", "hospital"}

    items = payload["items"]
    assert items
    for item in items:
        assert {
            "place_id",
            "name",
            "category",
            "lat",
            "lng",
            "distance_to_route_m",
            "distance_along_route_m",
            "reference_images_available",
        }.issubset(item.keys())
        assert item["category"] in {"hospital", "fuel"}


def test_routing_corridor_places_validation_error_for_short_geometry(client):
    register_user(client, email="corridor-invalid@example.com", password="Password123")
    tokens = login_user(client, email="corridor-invalid@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    response = client.post(
        "/v1/routing/corridor-places",
        headers=headers,
        json={
            "geometry": [[2.43, 6.37]],
            "radius_m": 120,
            "categories": ["hospital"],
            "limit": 5,
        },
    )
    assert response.status_code == 422, response.text
