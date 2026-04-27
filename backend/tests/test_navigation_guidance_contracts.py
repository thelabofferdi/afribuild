import uuid

from app.core.responses import ErrorCode
from tests.utils import auth_headers, login_user, register_user


def _fake_provider_route() -> dict:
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
                        "distance_m": 600.0,
                        "duration_s": 120.0,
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
                        "distance_m": 200.0,
                        "duration_s": 40.0,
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


def test_navigation_guidance_contract_fields(client, monkeypatch):
    register_user(client, email="nav-contract@example.com", password="Password123")
    tokens = login_user(client, email="nav-contract@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    async def fake_compute_routing(db, payload):
        _ = (db, payload)
        return _fake_provider_route()

    monkeypatch.setattr("app.services.navigation_service.compute_routing", fake_compute_routing)

    start = client.post(
        "/v1/navigation/sessions",
        headers=headers,
        json={
            "origin": {"lat": 6.37, "lng": 2.43},
            "destination": {"lat": 6.38, "lng": 2.44},
            "mode": "pieton",
        },
    )
    assert start.status_code == 200, start.text
    session_id = start.json()["data"]["session_id"]

    instructions = client.get(f"/v1/navigation/sessions/{session_id}/instructions", headers=headers)
    assert instructions.status_code == 200, instructions.text
    payload = instructions.json()["data"]
    assert {"items", "version", "source", "confidence_summary"}.issubset(payload.keys())
    assert payload["source"] in {"provider", "fallback"}
    assert payload["items"]

    first = payload["items"][0]
    assert {
        "index",
        "leg_index",
        "step_index",
        "maneuver_type",
        "distance_m",
        "duration_s",
        "geometry_index_start",
        "geometry_index_end",
        "trigger_distance_m",
        "instruction_text",
        "speech_text",
        "confidence",
        "maneuver_point",
    }.issubset(first.keys())

    position = client.post(
        f"/v1/navigation/sessions/{session_id}/position",
        headers=headers,
        json={"lat": 6.372, "lng": 2.432, "speed_kph": 4.0, "heading_deg": 90.0},
    )
    assert position.status_code == 200, position.text
    guidance = position.json()["data"]["guidance"]
    assert {
        "active_instruction_index",
        "distance_to_next_maneuver_m",
        "next_instruction",
        "should_announce",
        "off_route_distance_m",
    }.issubset(guidance.keys())

    guidance_get = client.get(f"/v1/navigation/sessions/{session_id}/guidance", headers=headers)
    assert guidance_get.status_code == 200, guidance_get.text
    guidance_payload = guidance_get.json()["data"]
    assert {
        "active_instruction_index",
        "distance_to_next_maneuver_m",
        "next_instruction",
        "should_announce",
        "eta_remaining_s",
        "off_route_distance_m",
        "off_route",
        "status",
    }.issubset(guidance_payload.keys())


def test_navigation_guidance_endpoints_forbid_cross_user_access(client, monkeypatch):
    register_user(client, email="nav-owner@example.com", password="Password123")
    owner_tokens = login_user(client, email="nav-owner@example.com", password="Password123")
    owner_headers = auth_headers(owner_tokens["access_token"])

    register_user(client, email="nav-other@example.com", password="Password123")
    other_tokens = login_user(client, email="nav-other@example.com", password="Password123")
    other_headers = auth_headers(other_tokens["access_token"])

    async def fake_compute_routing(db, payload):
        _ = (db, payload)
        return _fake_provider_route()

    monkeypatch.setattr("app.services.navigation_service.compute_routing", fake_compute_routing)

    created = client.post(
        "/v1/navigation/sessions",
        headers=owner_headers,
        json={
            "origin": {"lat": 6.37, "lng": 2.43},
            "destination": {"lat": 6.38, "lng": 2.44},
            "mode": "voiture",
        },
    )
    assert created.status_code == 200, created.text
    session_id = created.json()["data"]["session_id"]

    denied_instructions = client.get(f"/v1/navigation/sessions/{session_id}/instructions", headers=other_headers)
    assert denied_instructions.status_code == 403, denied_instructions.text
    assert denied_instructions.json()["error"]["code"] == ErrorCode.FORBIDDEN

    denied_guidance = client.get(f"/v1/navigation/sessions/{session_id}/guidance", headers=other_headers)
    assert denied_guidance.status_code == 403, denied_guidance.text
    assert denied_guidance.json()["error"]["code"] == ErrorCode.FORBIDDEN

    random_id = str(uuid.uuid4())
    denied_random = client.get(f"/v1/navigation/sessions/{random_id}/guidance", headers=other_headers)
    assert denied_random.status_code in {403, 404}
