"""Tests pour les améliorations navigation : Pydantic schemas, bearing, ETA, auto-reroute."""
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from tests.utils import auth_headers, login_user, register_user


_FAKE_ROUTE = {
    "alternatives": [
        {
            "provider": "provider",
            "geometry": [[2.39, 6.37], [2.40, 6.375], [2.41, 6.38]],
            "distance_m": 1500.0,
            "duration_s": 300.0,
            "score": 0.85,
            "confidence_score": 0.9,
            "penalty_reasons": [],
            "provider_steps": [
                {
                    "distance_m": 1500.0,
                    "duration_s": 300.0,
                    "maneuver": {"type": "turn", "modifier": "left", "location": [2.40, 6.375]},
                    "name": "Rue Test",
                    "leg_index": 0,
                    "step_index": 0,
                    "geometry_index_start": 0,
                    "geometry_index_end": 2,
                }
            ],
            "maneuver_source": "provider",
        }
    ],
    "cached": False,
}


def _start_session(client, headers):
    with patch(
        "app.services.navigation_service.compute_routing",
        new_callable=AsyncMock,
        return_value=_FAKE_ROUTE,
    ):
        resp = client.post(
            "/v1/navigation/sessions",
            json={
                "origin": {"lat": 6.37, "lng": 2.39},
                "destination": {"lat": 6.38, "lng": 2.41},
                "mode": "voiture",
            },
            headers=headers,
        )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


@pytest.fixture()
def auth_client(client: TestClient):
    register_user(client, email="nav@test.com", password="Test1234!")
    token = login_user(client, email="nav@test.com", password="Test1234!")["access_token"]
    return client, auth_headers(token)


def test_nav_start_invalid_body(client: TestClient) -> None:
    """POST sans 'origin' doit retourner 422."""
    register_user(client, email="nav2@test.com", password="Test1234!")
    token = login_user(client, email="nav2@test.com", password="Test1234!")["access_token"]
    resp = client.post(
        "/v1/navigation/sessions",
        json={"destination": {"lat": 6.38, "lng": 2.41}},
        headers=auth_headers(token),
    )
    assert resp.status_code == 422


def test_nav_position_invalid_body(client: TestClient) -> None:
    """POST position avec lat non-numérique → 422."""
    register_user(client, email="nav3@test.com", password="Test1234!")
    token = login_user(client, email="nav3@test.com", password="Test1234!")["access_token"]

    with patch(
        "app.services.navigation_service.compute_routing",
        new_callable=AsyncMock,
        return_value=_FAKE_ROUTE,
    ):
        start = client.post(
            "/v1/navigation/sessions",
            json={"origin": {"lat": 6.37, "lng": 2.39}, "destination": {"lat": 6.38, "lng": 2.41}},
            headers=auth_headers(token),
        )
    session_id = start.json()["data"]["id"]

    resp = client.post(
        f"/v1/navigation/sessions/{session_id}/position",
        json={"lat": "not_a_number", "lng": 2.40},
        headers=auth_headers(token),
    )
    assert resp.status_code == 422


def test_cumulative_distance_in_instructions(client: TestClient) -> None:
    """Les instructions doivent avoir cumulative_distance_m croissant."""
    register_user(client, email="nav4@test.com", password="Test1234!")
    token = login_user(client, email="nav4@test.com", password="Test1234!")["access_token"]
    headers = auth_headers(token)

    session = _start_session(client, headers)
    session_id = session["id"]

    with patch(
        "app.services.navigation_service.compute_routing",
        new_callable=AsyncMock,
        return_value=_FAKE_ROUTE,
    ):
        resp = client.get(f"/v1/navigation/sessions/{session_id}/instructions", headers=headers)
    assert resp.status_code == 200
    items = resp.json()["data"]["items"]
    assert len(items) >= 1
    cumulatives = [item["cumulative_distance_m"] for item in items]
    # Les distances cumulées doivent être non-décroissantes
    for i in range(1, len(cumulatives)):
        assert cumulatives[i] >= cumulatives[i - 1]


def test_eta_uses_speed_kph(client: TestClient) -> None:
    """Mise à jour de position avec speed_kph doit produire un ETA cohérent."""
    register_user(client, email="nav5@test.com", password="Test1234!")
    token = login_user(client, email="nav5@test.com", password="Test1234!")["access_token"]
    headers = auth_headers(token)

    session = _start_session(client, headers)
    session_id = session["id"]

    resp = client.post(
        f"/v1/navigation/sessions/{session_id}/position",
        json={"lat": 6.372, "lng": 2.392, "speed_kph": 30.0},
        headers=headers,
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    eta = data.get("last_eta_sec")
    assert eta is not None
    assert eta > 0


def test_remaining_geometry_in_position_update(client: TestClient) -> None:
    """La réponse de position doit inclure remaining_geometry."""
    register_user(client, email="nav6@test.com", password="Test1234!")
    token = login_user(client, email="nav6@test.com", password="Test1234!")["access_token"]
    headers = auth_headers(token)

    session = _start_session(client, headers)
    session_id = session["id"]

    resp = client.post(
        f"/v1/navigation/sessions/{session_id}/position",
        json={"lat": 6.370, "lng": 2.390},
        headers=headers,
    )
    assert resp.status_code == 200
    guidance = resp.json()["data"].get("guidance", {})
    assert "remaining_geometry" in guidance
    assert isinstance(guidance["remaining_geometry"], list)
