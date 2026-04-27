import asyncio
import json
import uuid

import asyncpg

from app.core.config import settings
from tests.utils import auth_headers, login_user, register_user


def _seed_landmark_feature(*, osm_id: int, name: str, lat: float, lng: float) -> None:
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
                json.dumps({"name": name, "amenity": "pharmacy"}),
                lng,
                lat,
                "© OpenStreetMap contributors (ODbL)",
            )
        finally:
            await conn.close()

    asyncio.run(_seed())


def _navigation_event_types(*, session_id: str) -> list[str]:
    async def _read() -> list[str]:
        dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(dsn)
        try:
            rows = await conn.fetch(
                """
                SELECT event_type
                FROM navigation_events_v1
                WHERE session_id = $1::uuid
                ORDER BY created_at ASC
                """,
                uuid.UUID(session_id),
            )
            return [str(row["event_type"]) for row in rows]
        finally:
            await conn.close()

    return asyncio.run(_read())


def test_navigation_landmark_is_attached_and_event_logged(client, monkeypatch):
    register_user(client, email="nav-landmark@example.com", password="Password123")
    tokens = login_user(client, email="nav-landmark@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    _seed_landmark_feature(osm_id=4101, name="Pharmacie Guidance", lat=6.372, lng=2.432)

    async def fake_compute_routing(db, payload):
        _ = (db, payload)
        return {
            "alternatives": [
                {
                    "rank": 1,
                    "provider": "osrm",
                    "geometry": [[2.43, 6.37], [2.431, 6.371], [2.432, 6.372], [2.433, 6.373]],
                    "distance_m": 1200.0,
                    "duration_s": 300.0,
                    "score": 0.94,
                    "confidence_score": 0.9,
                    "penalty_reasons": [],
                    "maneuver_source": "provider",
                    "provider_steps": [
                        {
                            "leg_index": 0,
                            "step_index": 0,
                            "distance_m": 550.0,
                            "duration_s": 110.0,
                            "maneuver": {
                                "type": "turn",
                                "modifier": "right",
                                "location": [2.432, 6.372],
                                "exit": None,
                            },
                            "street_name": "Avenue Test",
                            "destination_hint": "Centre",
                            "geometry_index_start": 1,
                            "geometry_index_end": 2,
                        },
                        {
                            "leg_index": 0,
                            "step_index": 1,
                            "distance_m": 150.0,
                            "duration_s": 30.0,
                            "maneuver": {
                                "type": "arrive",
                                "modifier": None,
                                "location": [2.433, 6.373],
                                "exit": None,
                            },
                            "street_name": None,
                            "destination_hint": None,
                            "geometry_index_start": 2,
                            "geometry_index_end": 3,
                        },
                    ],
                }
            ],
            "cached": False,
        }

    monkeypatch.setattr("app.services.navigation_service.compute_routing", fake_compute_routing)

    created = client.post(
        "/v1/navigation/sessions",
        headers=headers,
        json={
            "origin": {"lat": 6.37, "lng": 2.43},
            "destination": {"lat": 6.38, "lng": 2.44},
            "mode": "pieton",
        },
    )
    assert created.status_code == 200, created.text
    session_id = created.json()["data"]["session_id"]

    instructions = client.get(f"/v1/navigation/sessions/{session_id}/instructions", headers=headers)
    assert instructions.status_code == 200, instructions.text
    items = instructions.json()["data"]["items"]
    assert items
    assert any(item.get("landmark") is not None for item in items)

    event_types = _navigation_event_types(session_id=session_id)
    assert "landmark_attached" in set(event_types)
    assert "guidance_fallback_used" not in set(event_types)


def test_navigation_fallback_event_logged_when_steps_unavailable(client, monkeypatch):
    register_user(client, email="nav-fallback@example.com", password="Password123")
    tokens = login_user(client, email="nav-fallback@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    async def fake_compute_routing(db, payload):
        _ = (db, payload)
        return {
            "alternatives": [
                {
                    "rank": 1,
                    "provider": "fallback",
                    "geometry": [[2.43, 6.37], [2.44, 6.38]],
                    "distance_m": 1000.0,
                    "duration_s": 700.0,
                    "score": 0.8,
                    "confidence_score": 0.6,
                    "penalty_reasons": ["provider fallback in use"],
                    "maneuver_source": "fallback",
                    "provider_steps": [],
                }
            ],
            "cached": False,
        }

    monkeypatch.setattr("app.services.navigation_service.compute_routing", fake_compute_routing)

    created = client.post(
        "/v1/navigation/sessions",
        headers=headers,
        json={
            "origin": {"lat": 6.37, "lng": 2.43},
            "destination": {"lat": 6.38, "lng": 2.44},
            "mode": "voiture",
        },
    )
    assert created.status_code == 200, created.text
    session_id = created.json()["data"]["session_id"]

    instructions = client.get(f"/v1/navigation/sessions/{session_id}/instructions", headers=headers)
    assert instructions.status_code == 200, instructions.text
    payload = instructions.json()["data"]
    assert payload["source"] == "fallback"

    event_types = _navigation_event_types(session_id=session_id)
    assert "guidance_fallback_used" in set(event_types)
