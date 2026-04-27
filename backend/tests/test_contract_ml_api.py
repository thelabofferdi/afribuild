import app.api.v1.routes.contribute as contribute_routes
import app.api.v1.routes.predict as predict_routes
import app.services.traffic_model_service as traffic_model_service
from tests.utils import auth_headers, login_user, register_user


def test_contract_ml_predict_traffic_v1_fields(client, monkeypatch):
    async def fake_compute_routing(db, payload):
        _ = (db, payload)
        return {
            "alternatives": [
                {
                    "rank": 1,
                    "provider": "osrm",
                    "geometry": [[2.43, 6.37], [2.50, 6.45]],
                    "distance_m": 9500.0,
                    "duration_s": 800.0,
                    "score": 0.92,
                    "confidence_score": 0.87,
                    "penalty_reasons": [],
                }
            ],
            "cached": False,
        }

    monkeypatch.setattr(predict_routes, "compute_routing", fake_compute_routing)

    response = client.post(
        "/v1/predict/traffic",
        json={
            "origin": {"lat": 6.37, "lng": 2.43},
            "destination": {"lat": 6.45, "lng": 2.50},
            "mode": "voiture",
            "departure_time": "2026-04-20T08:00:00+00:00",
            "include_alternatives": True,
        },
    )
    assert response.status_code == 200, response.text

    payload = response.json()["data"]
    required_keys = {
        "mode",
        "predicted_travel_time_sec",
        "confidence_score",
        "model_version",
        "fallback_used",
        "traffic_level",
        "factors",
        "shadow",
        "alternatives",
    }
    assert required_keys.issubset(payload.keys())
    assert payload["model_version"]
    assert payload["fallback_used"] in {True, False}


def test_contract_ml_contribute_voice_v1_fields(client, monkeypatch):
    register_user(client, email="contract-voice@example.com", password="Password123")
    tokens = login_user(client, email="contract-voice@example.com", password="Password123")

    async def fake_transcribe(audio_url: str, lang: str) -> str:
        _ = (audio_url, lang)
        return "Bouchon important au carrefour"

    async def fake_extract(transcript: str, category_hint: str | None) -> dict:
        _ = (transcript, category_hint)
        return {
            "incident_type": "incident",
            "severity": "high",
            "summary": "Bouchon important",
            "inferred_location": {"lat": 6.39, "lng": 2.45},
            "missing_fields": [],
            "confidence": 0.84,
            "provider_status": "ok",
        }

    monkeypatch.setattr(contribute_routes, "transcribe_audio", fake_transcribe)
    monkeypatch.setattr(contribute_routes, "extract_voice_report", fake_extract)

    response = client.post(
        "/v1/contribute",
        headers=auth_headers(tokens["access_token"]),
        json={
            "kind": "voice",
            "audio_url": "s3://bucket/audio.ogg",
            "lang": "fon",
            "category_hint": "transport",
        },
    )
    assert response.status_code == 201, response.text

    payload = response.json()["data"]
    suggested = payload["suggested"]
    assert payload["provider_status"] in {"ok", "degraded", "not_used"}
    assert {"incident_type", "severity", "summary", "geo_hint", "confidence_score", "provider_status"}.issubset(
        suggested.keys()
    )
    assert suggested["geo_hint"] == {"lat": 6.39, "lng": 2.45}
    assert 0.0 <= suggested["confidence_score"] <= 1.0


def test_contract_ml_predict_meta_v1_fields(client):
    response = client.get("/v1/predict/traffic/meta")
    assert response.status_code == 200, response.text
    payload = response.json()["data"]

    required = {
        "enabled",
        "shadow_mode",
        "model_name",
        "model_version",
        "artifact_path",
        "artifact_status",
        "trained_at",
        "metrics",
    }
    assert required.issubset(payload.keys())
    assert isinstance(payload["metrics"], dict)
    assert "online" in payload["metrics"]
    online = payload["metrics"]["online"]
    assert {
        "mae_proxy",
        "error_p95_proxy",
        "feature_coverage",
        "fallback_rate",
        "samples",
    }.issubset(online.keys())
    assert "canary" in payload
    assert {
        "enabled",
        "rollout_percent",
        "hash_header",
        "allow_anonymous",
        "salt_configured",
    }.issubset(payload["canary"].keys())


def test_contract_ml_canary_assignment_is_deterministic(monkeypatch):
    monkeypatch.setattr(traffic_model_service.settings, "TRAFFIC_MODEL_CANARY_ENABLED", True)
    monkeypatch.setattr(traffic_model_service.settings, "TRAFFIC_MODEL_CANARY_PERCENT", 37.5)
    monkeypatch.setattr(traffic_model_service.settings, "TRAFFIC_MODEL_CANARY_SALT", "test-salt")
    monkeypatch.setattr(traffic_model_service.settings, "TRAFFIC_MODEL_CANARY_ALLOW_ANONYMOUS", True)

    first = traffic_model_service.resolve_canary_assignment(
        user_id="user-123",
        header_value=None,
        request_fingerprint="fp-ignored",
    )
    second = traffic_model_service.resolve_canary_assignment(
        user_id="user-123",
        header_value=None,
        request_fingerprint="fp-ignored",
    )

    assert first["enabled"] is True
    assert first["selected"] == second["selected"]
    assert first["bucket"] == second["bucket"]
    assert first["threshold"] == second["threshold"]
    assert first["key_source"] == "user_id"


def test_contract_ml_predict_traffic_fallback_when_artifact_missing(client, monkeypatch, tmp_path):
    async def fake_compute_routing(db, payload):
        _ = (db, payload)
        return {
            "alternatives": [
                {
                    "rank": 1,
                    "provider": "osrm",
                    "geometry": [[2.43, 6.37], [2.50, 6.45]],
                    "distance_m": 9500.0,
                    "duration_s": 800.0,
                    "score": 0.92,
                    "confidence_score": 0.87,
                    "penalty_reasons": [],
                }
            ],
            "cached": False,
        }

    monkeypatch.setattr(predict_routes, "compute_routing", fake_compute_routing)
    missing_path = str(tmp_path / "missing_eta_artifact.json")
    monkeypatch.setattr(predict_routes.settings, "TRAFFIC_MODEL_ENABLED", True)
    monkeypatch.setattr(predict_routes.settings, "TRAFFIC_MODEL_ARTIFACT_PATH", missing_path)
    monkeypatch.setattr(traffic_model_service.settings, "TRAFFIC_MODEL_ENABLED", True)
    monkeypatch.setattr(traffic_model_service.settings, "TRAFFIC_MODEL_ARTIFACT_PATH", missing_path)

    response = client.post(
        "/v1/predict/traffic",
        json={
            "origin": {"lat": 6.37, "lng": 2.43},
            "destination": {"lat": 6.45, "lng": 2.50},
            "mode": "voiture",
            "departure_time": "2026-04-20T08:00:00+00:00",
            "include_alternatives": False,
        },
    )
    assert response.status_code == 200, response.text

    payload = response.json()["data"]
    assert payload["fallback_used"] is True
    assert payload["model_version"] == "heuristic_v0"
    assert payload["factors"]["fallback_reason"] == "artifact_missing_or_invalid"


def test_contract_ml_risk_zones_v1_fields(client):
    response = client.get(
        "/v1/risk/zones",
        params={
            "min_lat": 6.35,
            "max_lat": 6.40,
            "min_lng": 2.42,
            "max_lng": 2.45,
            "since_hours": 24,
            "mode": "voiture",
            "limit": 50,
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]

    assert {"items", "meta"}.issubset(payload.keys())
    assert {
        "total_count",
        "cached",
        "generated_at",
        "inputs",
    }.issubset(payload["meta"].keys())

    if payload["items"]:
        item = payload["items"][0]
        assert {
            "zone_id",
            "center_lat",
            "center_lng",
            "risk_level",
            "risk_score",
            "factors",
        }.issubset(item.keys())


def test_contract_privacy_consent_gps_v1_fields(client):
    register_user(client, email="contract-privacy@example.com", password="Password123")
    tokens = login_user(client, email="contract-privacy@example.com", password="Password123")

    update_response = client.post(
        "/v1/privacy/consent/gps",
        headers=auth_headers(tokens["access_token"]),
        json={
            "enabled": True,
            "consent_version": "v1.0",
            "source": "mobile_settings",
        },
    )
    assert update_response.status_code == 200, update_response.text
    payload = update_response.json()["data"]
    assert {
        "enabled",
        "consent_version",
        "source",
        "updated_at",
        "last_enabled_at",
        "last_disabled_at",
    }.issubset(payload.keys())
    assert payload["enabled"] is True
    assert payload["consent_version"] == "v1.0"

    get_response = client.get(
        "/v1/privacy/consent/gps",
        headers=auth_headers(tokens["access_token"]),
    )
    assert get_response.status_code == 200, get_response.text
    get_payload = get_response.json()["data"]
    assert get_payload["enabled"] is True
    assert get_payload["consent_version"] == "v1.0"


def test_contract_telemetry_gps_batch_v1_fields(client):
    register_user(client, email="contract-telemetry@example.com", password="Password123")
    tokens = login_user(client, email="contract-telemetry@example.com", password="Password123")

    consent_response = client.post(
        "/v1/privacy/consent/gps",
        headers=auth_headers(tokens["access_token"]),
        json={
            "enabled": True,
            "consent_version": "v1.0",
            "source": "mobile_settings",
        },
    )
    assert consent_response.status_code == 200, consent_response.text

    batch_request = {
        "points": [
            {
                "recorded_at": "2026-04-19T10:00:00+00:00",
                "lat": 6.3701,
                "lng": 2.4302,
                "speed_kph": 22.0,
                "heading": 90.0,
                "accuracy_m": 20.0,
                "mode": "voiture",
                "trip_hint": "morning_commute",
            }
        ]
    }
    response = client.post(
        "/v1/telemetry/gps/batch",
        headers={
            **auth_headers(tokens["access_token"]),
            "Idempotency-Key": "contract-gps-idem-001",
        },
        json=batch_request,
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert {
        "accepted_count",
        "rejected_count",
        "rejection_reasons",
        "batch_size",
        "idempotency_replayed",
    }.issubset(payload.keys())
    assert payload["accepted_count"] >= 0
    assert payload["rejected_count"] >= 0
    assert payload["idempotency_replayed"] is False

    replay = client.post(
        "/v1/telemetry/gps/batch",
        headers={
            **auth_headers(tokens["access_token"]),
            "Idempotency-Key": "contract-gps-idem-001",
        },
        json=batch_request,
    )
    assert replay.status_code == 200, replay.text
    replay_payload = replay.json()["data"]
    assert replay_payload["idempotency_replayed"] is True
