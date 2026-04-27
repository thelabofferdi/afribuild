from __future__ import annotations

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock

from tests.utils import auth_headers, login_user, register_user


def test_context_routes_contracts(client, monkeypatch):
    register_user(client, email="ctx-user@example.com", password="Password123")
    tokens = login_user(client, email="ctx-user@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    context_id = uuid.uuid4()
    now = datetime.now(timezone.utc)

    monkeypatch.setattr(
        "app.api.v1.routes.context.prewarm_context",
        AsyncMock(
            return_value={
                "context_id": context_id,
                "route_hash": "abc123",
                "status": "ready",
                "cached": False,
                "mode": "voiture",
                "expires_at": now,
            }
        ),
    )

    monkeypatch.setattr(
        "app.api.v1.routes.context.get_context",
        AsyncMock(
            return_value={
                "context_id": str(context_id),
                "route_hash": "abc123",
                "status": "ready",
                "mode": "voiture",
                "source": "routing_compute",
                "corridor_radius_m": 90,
                "origin": {"lat": 6.37, "lng": 2.43},
                "destination": {"lat": 6.38, "lng": 2.44},
                "geometry": [[2.43, 6.37], [2.44, 6.38]],
                "segments": [
                    {
                        "segment_index": 0,
                        "geometry_index_start": 0,
                        "geometry_index_end": 1,
                        "maneuver_type": "arrive",
                        "distance_m": 1200.0,
                        "duration_s": 300.0,
                        "anchor_lat": 6.38,
                        "anchor_lng": 2.44,
                        "features": [],
                    }
                ],
                "generated_at": now,
                "cached": False,
                "version": "v1",
            }
        ),
    )

    monkeypatch.setattr(
        "app.api.v1.routes.context.get_context_cues",
        AsyncMock(
            return_value={
                "context_id": str(context_id),
                "items": [
                    {
                        "cue_index": 0,
                        "cue_type": "turn_right",
                        "segment_index": 0,
                        "instruction_text": "Tournez a droite",
                        "speech_text": "Tournez a droite",
                        "maneuver_point": {"lat": 6.375, "lng": 2.435},
                        "trigger_distance_m": 250.0,
                        "confidence": 0.8,
                        "landmark": None,
                        "source": "deterministic_v1",
                    }
                ],
                "version": "v1",
                "source": "deterministic_v1",
                "cached": False,
            }
        ),
    )

    prewarm = client.post(
        "/v1/context/prewarm",
        headers=headers,
        json={
            "origin": {"lat": 6.37, "lng": 2.43},
            "destination": {"lat": 6.38, "lng": 2.44},
            "mode": "voiture",
        },
    )
    assert prewarm.status_code == 200, prewarm.text
    prewarm_data = prewarm.json()["data"]
    assert prewarm_data["context_id"] == str(context_id)
    assert prewarm_data["status"] == "ready"

    context = client.get(f"/v1/context/{context_id}", headers=headers)
    assert context.status_code == 200, context.text
    context_data = context.json()["data"]
    assert context_data["context_id"] == str(context_id)
    assert context_data["segments"]

    cues = client.get(f"/v1/context/{context_id}/cues", headers=headers)
    assert cues.status_code == 200, cues.text
    cues_data = cues.json()["data"]
    assert cues_data["context_id"] == str(context_id)
    assert len(cues_data["items"]) == 1
