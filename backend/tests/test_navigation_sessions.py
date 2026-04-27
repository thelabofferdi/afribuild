from tests.utils import auth_headers, login_user, register_user


def test_navigation_session_start_update_reroute_arrive_and_share(client, monkeypatch):
    register_user(client, email="nav-user@example.com", password="Password123")
    tokens = login_user(client, email="nav-user@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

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
                }
            ],
            "cached": False,
        }

    monkeypatch.setattr("app.services.navigation_service.compute_routing", fake_compute_routing)

    start = client.post(
        "/v1/navigation/sessions",
        headers=headers,
        json={
            "origin": {"lat": 6.37, "lng": 2.43},
            "destination": {"lat": 6.38, "lng": 2.44},
            "mode": "voiture",
        },
    )
    assert start.status_code == 200, start.text
    session = start.json()["data"]
    session_id = session["session_id"]

    instructions = client.get(f"/v1/navigation/sessions/{session_id}/instructions", headers=headers)
    assert instructions.status_code == 200, instructions.text
    instructions_payload = instructions.json()["data"]
    assert instructions_payload["items"]
    first_instruction = instructions_payload["items"][0]
    assert "maneuver_type" in first_instruction
    assert "maneuver_point" in first_instruction
    assert "trigger_distance_m" in first_instruction
    assert instructions_payload["version"] == "v1_landmarks"

    position = client.post(
        f"/v1/navigation/sessions/{session_id}/position",
        headers=headers,
        json={"lat": 6.39, "lng": 2.45, "speed_kph": 25.0, "heading_deg": 90.0},
    )
    assert position.status_code == 200, position.text
    position_payload = position.json()["data"]
    assert "guidance" in position_payload
    assert "next_instruction" in position_payload["guidance"]

    guidance = client.get(f"/v1/navigation/sessions/{session_id}/guidance", headers=headers)
    assert guidance.status_code == 200, guidance.text
    guidance_payload = guidance.json()["data"]
    assert "active_instruction_index" in guidance_payload
    assert "distance_to_next_maneuver_m" in guidance_payload
    assert "next_instruction" in guidance_payload
    assert "should_announce" in guidance_payload

    reroute = client.post(f"/v1/navigation/sessions/{session_id}/reroute", headers=headers)
    assert reroute.status_code == 200, reroute.text
    assert reroute.json()["data"]["reroute_count"] == 1

    share = client.post(f"/v1/navigation/sessions/{session_id}/share", headers=headers)
    assert share.status_code == 200, share.text
    share_payload = share.json()["data"]
    assert share_payload["share_id"]

    public_eta = client.get(f"/v1/navigation/share/{share_payload['share_token']}")
    assert public_eta.status_code == 200, public_eta.text
    assert public_eta.json()["data"]["share_id"] == share_payload["share_id"]

    arrive = client.post(f"/v1/navigation/sessions/{session_id}/arrive", headers=headers)
    assert arrive.status_code == 200, arrive.text
    assert arrive.json()["data"]["status"] == "arrived"
