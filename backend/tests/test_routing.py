import httpx

import app.services.routing_service as routing_service
from app.services.routing_service import RoutingProviderError, normalize_request_payload, score_routes
from tests.utils import auth_headers, login_user, register_user


def test_extract_provider_steps_parses_maneuvers_and_indices():
    geometry = [[2.43, 6.37], [2.431, 6.371], [2.432, 6.372], [2.433, 6.373]]
    route = {
        "legs": [
            {
                "steps": [
                    {
                        "distance": 140.0,
                        "duration": 25.0,
                        "name": "Rue des Tests",
                        "destinations": "Centre",
                        "maneuver": {
                            "type": "turn",
                            "modifier": "right",
                            "location": [2.432, 6.372],
                        },
                        "geometry": {
                            "coordinates": [[2.431, 6.371], [2.432, 6.372]],
                        },
                    },
                    {
                        "distance": 80.0,
                        "duration": 12.0,
                        "name": "",
                        "destinations": "",
                        "maneuver": {
                            "type": "arrive",
                            "location": [2.433, 6.373],
                        },
                    },
                ]
            }
        ]
    }

    steps = routing_service._extract_provider_steps(route, geometry)
    assert len(steps) == 2

    first = steps[0]
    assert first["maneuver"]["type"] == "turn"
    assert first["maneuver"]["modifier"] == "right"
    assert first["street_name"] == "Rue des Tests"
    assert first["destination_hint"] == "Centre"
    assert first["geometry_index_start"] <= first["geometry_index_end"]

    second = steps[1]
    assert second["maneuver"]["type"] == "arrive"
    assert second["geometry_index_start"] <= second["geometry_index_end"]


def test_score_routes_preserves_provider_steps_source():
    route = {
        "provider": "osrm",
        "mode": "voiture",
        "geometry": [[2.43, 6.37], [2.44, 6.38]],
        "distance_m": 1200.0,
        "duration_s": 160.0,
        "provider_steps": [
            {
                "leg_index": 0,
                "step_index": 0,
                "distance_m": 1200.0,
                "duration_s": 160.0,
                "maneuver": {
                    "type": "arrive",
                    "modifier": None,
                    "location": [2.44, 6.38],
                    "exit": None,
                },
                "street_name": "Rue A",
                "destination_hint": None,
                "geometry_index_start": 0,
                "geometry_index_end": 1,
            }
        ],
        "maneuver_source": "provider",
    }

    scored = score_routes([route], signals=[], avoid_categories=set(), prefer_fastest=True)
    assert len(scored) == 1
    assert scored[0]["provider_steps"]
    assert scored[0]["maneuver_source"] == "provider"


def test_score_routes_builds_fallback_steps_without_provider_steps():
    route = {
        "provider": "osrm",
        "mode": "pieton",
        "geometry": [[2.43, 6.37], [2.431, 6.371], [2.432, 6.372]],
        "distance_m": 300.0,
        "duration_s": 260.0,
    }

    scored = score_routes([route], signals=[], avoid_categories=set(), prefer_fastest=True)
    assert len(scored) == 1
    assert scored[0]["provider_steps"]
    assert scored[0]["maneuver_source"] == "fallback"


def test_routing_normalize_request_payload_is_stable():
    payload_a = {
        "origin": {"lat": 6.3700123, "lng": 2.4300456},
        "destination": {"lat": 6.5000999, "lng": 2.4800999},
        "mode": "VOITURE",
        "options": {
            "alternatives": 3,
            "avoid_categories": ["Incident", "flood", "incident"],
            "prefer_fastest": True,
        },
    }
    payload_b = {
        "destination": {"lng": 2.4800998, "lat": 6.5000998},
        "origin": {"lng": 2.4300455, "lat": 6.3700122},
        "mode": "voiture",
        "options": {
            "avoid_categories": ["flood", "incident"],
            "prefer_fastest": True,
            "alternatives": 3,
        },
    }

    assert normalize_request_payload(payload_a) == normalize_request_payload(payload_b)


def test_routing_score_penalizes_risky_route():
    routes = [
        {
            "provider": "osrm",
            "geometry": [[2.43, 6.37], [2.44, 6.38]],
            "distance_m": 1200.0,
            "duration_s": 160.0,
        },
        {
            "provider": "osrm",
            "geometry": [[2.60, 6.60], [2.61, 6.61]],
            "distance_m": 1200.0,
            "duration_s": 160.0,
        },
    ]
    signals = [{"lat": 6.37, "lng": 2.43, "category": "incident"}]

    scored = score_routes(routes, signals, avoid_categories={"incident"}, prefer_fastest=True)
    by_geometry = {tuple(tuple(point) for point in item["geometry"]): item for item in scored}

    risky = by_geometry[((2.43, 6.37), (2.44, 6.38))]
    safer = by_geometry[((2.60, 6.60), (2.61, 6.61))]

    assert risky["score"] < safer["score"]
    assert risky["penalty_reasons"]


def test_routing_compute_nominal_provider(client, monkeypatch):
    register_user(client, email="routing-nominal@example.com", password="Password123")
    tokens = login_user(client, email="routing-nominal@example.com", password="Password123")

    async def fake_get_cached(cache_key: str):
        return None

    async def fake_set_cached(cache_key: str, payload: dict):
        return None

    async def fake_signals(db, origin, destination):
        return []

    async def fake_fetch(origin, destination, mode, alternatives):
        return [
            {
                "provider": "osrm",
                "geometry": [[2.43, 6.37], [2.50, 6.45]],
                "distance_m": 9800.0,
                "duration_s": 820.0,
            },
            {
                "provider": "osrm",
                "geometry": [[2.43, 6.37], [2.52, 6.48]],
                "distance_m": 10100.0,
                "duration_s": 860.0,
            },
        ]

    monkeypatch.setattr(routing_service, "_get_cached_response", fake_get_cached)
    monkeypatch.setattr(routing_service, "_set_cached_response", fake_set_cached)
    monkeypatch.setattr(routing_service, "_load_recent_signals", fake_signals)
    monkeypatch.setattr(routing_service, "_fetch_provider_routes", fake_fetch)

    response = client.post(
        "/v1/routing/compute",
        headers=auth_headers(tokens["access_token"]),
        json={
            "origin": {"lat": 6.37, "lng": 2.43},
            "destination": {"lat": 6.45, "lng": 2.50},
            "mode": "voiture",
            "options": {"alternatives": 2},
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["cached"] is False
    assert len(payload["alternatives"]) == 2
    assert payload["alternatives"][0]["provider"] == "osrm"


def test_routing_compute_contract_stable_fields_and_alternative_bounds(client, monkeypatch):
    register_user(client, email="routing-contract@example.com", password="Password123")
    tokens = login_user(client, email="routing-contract@example.com", password="Password123")

    async def fake_get_cached(cache_key: str):
        return None

    async def fake_set_cached(cache_key: str, payload: dict):
        return None

    async def fake_signals(db, origin, destination):
        return [{"lat": 6.39, "lng": 2.46, "category": "incident"}]

    async def fake_fetch(origin, destination, mode, alternatives):
        return [
            {
                "provider": "osrm",
                "geometry": [[2.43, 6.37], [2.48, 6.41]],
                "distance_m": 8100.0,
                "duration_s": 700.0,
            },
            {
                "provider": "osrm",
                "geometry": [[2.43, 6.37], [2.49, 6.43]],
                "distance_m": 8600.0,
                "duration_s": 760.0,
            },
            {
                "provider": "osrm",
                "geometry": [[2.43, 6.37], [2.50, 6.45]],
                "distance_m": 9300.0,
                "duration_s": 810.0,
            },
        ]

    monkeypatch.setattr(routing_service, "_get_cached_response", fake_get_cached)
    monkeypatch.setattr(routing_service, "_set_cached_response", fake_set_cached)
    monkeypatch.setattr(routing_service, "_load_recent_signals", fake_signals)
    monkeypatch.setattr(routing_service, "_fetch_provider_routes", fake_fetch)

    response = client.post(
        "/v1/routing/compute",
        headers=auth_headers(tokens["access_token"]),
        json={
            "origin": {"lat": 6.37, "lng": 2.43},
            "destination": {"lat": 6.45, "lng": 2.50},
            "mode": "voiture",
            "options": {
                "alternatives": 3,
                "avoid_categories": ["incident"],
                "prefer_fastest": True,
            },
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["cached"] is False
    assert payload["ranking_version"] == "v1_signals"
    alternatives = payload["alternatives"]
    assert 1 <= len(alternatives) <= 3
    assert len(alternatives) == 3

    required_keys = {
        "rank",
        "provider",
        "geometry",
        "distance_m",
        "duration_s",
        "score",
        "confidence_score",
        "penalty_reasons",
        "guidance_steps",
    }
    for index, alternative in enumerate(alternatives, start=1):
        assert required_keys.issubset(alternative.keys())
        assert alternative["rank"] == index
        assert alternative["provider"]
        assert alternative["geometry"]
        assert isinstance(alternative["penalty_reasons"], list)
        assert isinstance(alternative["guidance_steps"], list)
        assert alternative["guidance_steps"]
        first_step = alternative["guidance_steps"][0]
        assert {"instruction_text", "speech_text", "maneuver_type", "trigger_distance_m"}.issubset(first_step)


def test_routing_compute_fallback_on_provider_error(client, monkeypatch):
    register_user(client, email="routing-fallback@example.com", password="Password123")
    tokens = login_user(client, email="routing-fallback@example.com", password="Password123")

    async def fake_get_cached(cache_key: str):
        return None

    async def fake_set_cached(cache_key: str, payload: dict):
        return None

    async def fake_signals(db, origin, destination):
        return []

    async def fake_fetch(origin, destination, mode, alternatives):
        raise RoutingProviderError("provider unavailable")

    monkeypatch.setattr(routing_service, "_get_cached_response", fake_get_cached)
    monkeypatch.setattr(routing_service, "_set_cached_response", fake_set_cached)
    monkeypatch.setattr(routing_service, "_load_recent_signals", fake_signals)
    monkeypatch.setattr(routing_service, "_fetch_provider_routes", fake_fetch)

    response = client.post(
        "/v1/routing/compute",
        headers=auth_headers(tokens["access_token"]),
        json={
            "origin": {"lat": 6.37, "lng": 2.43},
            "destination": {"lat": 6.45, "lng": 2.50},
            "mode": "moto",
            "options": {"alternatives": 1},
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert len(payload["alternatives"]) == 1
    assert payload["alternatives"][0]["provider"] == "fallback"
    assert payload["alternatives"][0]["guidance_steps"]


def test_routing_compute_fallback_on_provider_timeout(client, monkeypatch):
    register_user(client, email="routing-timeout@example.com", password="Password123")
    tokens = login_user(client, email="routing-timeout@example.com", password="Password123")

    async def fake_get_cached(cache_key: str):
        return None

    async def fake_set_cached(cache_key: str, payload: dict):
        return None

    async def fake_signals(db, origin, destination):
        return []

    async def fake_fetch(origin, destination, mode, alternatives):
        raise httpx.ReadTimeout("provider timeout")

    monkeypatch.setattr(routing_service, "_get_cached_response", fake_get_cached)
    monkeypatch.setattr(routing_service, "_set_cached_response", fake_set_cached)
    monkeypatch.setattr(routing_service, "_load_recent_signals", fake_signals)
    monkeypatch.setattr(routing_service, "_fetch_provider_routes", fake_fetch)

    response = client.post(
        "/v1/routing/compute",
        headers=auth_headers(tokens["access_token"]),
        json={
            "origin": {"lat": 6.37, "lng": 2.43},
            "destination": {"lat": 6.45, "lng": 2.50},
            "mode": "pieton",
            "options": {"alternatives": 1},
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert len(payload["alternatives"]) == 1
    assert payload["alternatives"][0]["provider"] == "fallback"
