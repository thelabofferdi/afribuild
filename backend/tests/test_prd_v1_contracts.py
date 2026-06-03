import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import asyncpg

import app.api.v1.routes.contribute as contribute_routes
import app.api.v1.routes.predict as predict_routes
import app.services.traffic_model_service as traffic_model_service
from app.core.config import settings
from app.core.responses import ErrorCode
from app.models.contribution import ContributionStatus
from tests.utils import auth_headers, create_user_in_db, login_user, register_user


def _create_published_contribution_with_location(
    *,
    author_id: str,
    title: str,
    category: str,
    lat: float,
    lng: float,
) -> str:
    async def _create() -> str:
        dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(dsn)
        contribution_id = uuid.uuid4()
        try:
            await conn.execute(
                """
                INSERT INTO contributions (
                    id,
                    author_id,
                    title,
                    body,
                    category,
                    status,
                    lat,
                    lng,
                    media_refs,
                    policy_score,
                    spam_risk,
                    quality_score,
                    idempotency_key,
                    created_at,
                    updated_at,
                    published_at
                ) VALUES (
                    $1,
                    $2,
                    $3,
                    $4,
                    $5,
                    $6::contributionstatus,
                    $7,
                    $8,
                    $9::text[],
                    NULL,
                    NULL,
                    NULL,
                    NULL,
                    timezone('utc', now()),
                    timezone('utc', now()),
                    $10
                )
                """,
                contribution_id,
                uuid.UUID(author_id),
                title,
                f"Body for {title}",
                category,
                ContributionStatus.published.value,
                lat,
                lng,
                [],
                datetime.now(timezone.utc),
            )
        finally:
            await conn.close()
        return str(contribution_id)

    return asyncio.run(_create())


def test_features_bbox_returns_feature_collection(client):
    author_id = create_user_in_db(email="features-bbox@example.com", password="Password123")
    in_bounds_id = _create_published_contribution_with_location(
        author_id=author_id,
        title="In bounds feature",
        category="transport",
        lat=6.371,
        lng=2.431,
    )
    out_bounds_id = _create_published_contribution_with_location(
        author_id=author_id,
        title="Out bounds feature",
        category="transport",
        lat=7.100,
        lng=2.431,
    )

    response = client.get(
        "/v1/features",
        params={
            "bbox": "2.42,6.36,2.44,6.38",
            "category": "transport",
            "limit": 50,
        },
    )
    assert response.status_code == 200, response.text

    payload = response.json()["data"]
    assert payload["type"] == "FeatureCollection"
    assert payload["bbox"] == [2.42, 6.36, 2.44, 6.38]
    features = payload["features"]
    ids = {item["id"] for item in features}
    assert in_bounds_id in ids
    assert out_bounds_id not in ids


def test_features_bbox_invalid_contract_returns_validation_error(client):
    response = client.get("/v1/features", params={"bbox": "2.50,6.50,2.40,6.40"})
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == ErrorCode.VALIDATION_ERROR


def test_contribute_unified_text_and_idempotency(client):
    register_user(client, email="contribute-user@example.com", password="Password123")
    tokens = login_user(client, email="contribute-user@example.com", password="Password123")

    response = client.post(
        "/v1/contribute",
        headers={
            **auth_headers(tokens["access_token"]),
            "Idempotency-Key": "contrib-idem-001",
        },
        json={
            "kind": "text",
            "title": "Route degradee",
            "body": "Nid de poule profond",
            "category": "transport",
            "lat": 6.37,
            "lng": 2.43,
            "media_refs": [],
        },
    )
    assert response.status_code == 201, response.text
    payload = response.json()["data"]
    assert payload["mode"] == "text"
    assert payload["contribution"]["status"] == "draft"
    assert payload["idempotency_replayed"] is False

    replay = client.post(
        "/v1/contribute",
        headers={
            **auth_headers(tokens["access_token"]),
            "Idempotency-Key": "contrib-idem-001",
        },
        json={
            "kind": "text",
            "title": "Changed title should not apply",
            "body": "Changed body",
            "category": "transport",
        },
    )
    assert replay.status_code == 201, replay.text
    replay_payload = replay.json()["data"]
    assert replay_payload["mode"] == "replay"
    assert replay_payload["idempotency_replayed"] is True
    assert replay_payload["contribution"]["id"] == payload["contribution"]["id"]


def test_contribute_unified_voice_degrades_on_provider_failure(client, monkeypatch):
    register_user(client, email="contribute-voice@example.com", password="Password123")
    tokens = login_user(client, email="contribute-voice@example.com", password="Password123")

    async def failing_transcribe(audio_url: str, lang: str) -> str:
        raise RuntimeError("provider down")

    monkeypatch.setattr(contribute_routes, "transcribe_audio", failing_transcribe)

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
    assert payload["mode"] == "voice"
    assert payload["provider_status"] == "degraded"
    assert payload["contribution"]["status"] == "draft"
    assert "transcript" in payload["suggested"]["missing_fields"]


def test_contribute_unified_voice_degrades_on_empty_transcript(client, monkeypatch):
    register_user(client, email="contribute-empty-voice@example.com", password="Password123")
    tokens = login_user(client, email="contribute-empty-voice@example.com", password="Password123")

    async def empty_transcribe(audio_url: str, lang: str) -> str:
        assert audio_url == "s3://bucket/empty-audio.ogg"
        assert lang == "fr"
        return ""

    monkeypatch.setattr(contribute_routes, "transcribe_audio", empty_transcribe)

    response = client.post(
        "/v1/contribute",
        headers=auth_headers(tokens["access_token"]),
        json={
            "kind": "voice",
            "audio_url": "s3://bucket/empty-audio.ogg",
            "lang": "fr",
            "category_hint": "incident",
            "lat": 6.37,
            "lng": 2.43,
        },
    )
    assert response.status_code == 201, response.text
    payload = response.json()["data"]
    assert payload["mode"] == "voice"
    assert payload["provider_status"] == "degraded"
    assert "transcript" in payload["suggested"]["missing_fields"]
    assert payload["contribution"]["body"] == "Transcription indisponible. Validation utilisateur requise."


def test_predict_traffic_returns_baseline_prediction(client, monkeypatch):
    async def fake_compute_routing(db, payload):
        _ = db
        assert payload["mode"] == "voiture"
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
    assert payload["mode"] == "voiture"
    assert payload["predicted_travel_time_sec"] > 0
    assert payload["traffic_level"] in {"low", "medium", "high"}
    assert payload["confidence_score"] > 0
    assert payload["model_version"]
    assert payload["fallback_used"] in {True, False}
    assert "shadow" in payload
    assert payload["alternatives"]


def test_predict_traffic_invalid_departure_time_returns_validation_error(client):
    response = client.post(
        "/v1/predict/traffic",
        json={
            "origin": {"lat": 6.37, "lng": 2.43},
            "destination": {"lat": 6.45, "lng": 2.50},
            "mode": "voiture",
            "departure_time": "invalid-datetime",
        },
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == ErrorCode.VALIDATION_ERROR


def test_predict_traffic_uses_model_prediction_when_available(client, monkeypatch):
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
                    "penalty_reasons": ["recent incident reports nearby"],
                }
            ],
            "cached": False,
        }

    def fake_predict_eta_duration(**kwargs):
        assert kwargs["mode"] == "voiture"
        return {
            "predicted_travel_time_sec": 1044.0,
            "confidence_score": 0.88,
            "model_version": "eta_v1_test",
            "fallback_used": False,
            "factors": {"model_multiplier": 1.18},
        }

    monkeypatch.setattr(predict_routes, "compute_routing", fake_compute_routing)
    monkeypatch.setattr(predict_routes, "predict_eta_duration", fake_predict_eta_duration)
    monkeypatch.setattr(predict_routes.settings, "TRAFFIC_MODEL_CANARY_ENABLED", True)
    monkeypatch.setattr(predict_routes.settings, "TRAFFIC_MODEL_CANARY_PERCENT", 100.0)
    monkeypatch.setattr(predict_routes.settings, "TRAFFIC_MODEL_CANARY_SALT", "test-canary-salt")
    monkeypatch.setattr(traffic_model_service.settings, "TRAFFIC_MODEL_CANARY_ENABLED", True)
    monkeypatch.setattr(traffic_model_service.settings, "TRAFFIC_MODEL_CANARY_PERCENT", 100.0)
    monkeypatch.setattr(traffic_model_service.settings, "TRAFFIC_MODEL_CANARY_SALT", "test-canary-salt")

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
    assert payload["model_version"] == "eta_v1_test"
    assert payload["fallback_used"] is False
    assert payload["predicted_travel_time_sec"] == 1044.0
    assert payload["shadow"]["selected_source"] == "model"


def test_predict_traffic_meta_returns_model_metadata(client):
    response = client.get("/v1/predict/traffic/meta")
    assert response.status_code == 200, response.text

    payload = response.json()["data"]
    assert {"enabled", "shadow_mode", "model_name", "model_version", "artifact_status"}.issubset(
        payload.keys()
    )


def test_privacy_consent_gps_opt_in_out_and_audit_log(client):
    register_user(client, email="privacy-consent@example.com", password="Password123")
    tokens = login_user(client, email="privacy-consent@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    initial = client.get("/v1/privacy/consent/gps", headers=headers)
    assert initial.status_code == 200, initial.text
    initial_payload = initial.json()["data"]
    assert initial_payload["enabled"] is False

    enabled = client.post(
        "/v1/privacy/consent/gps",
        headers=headers,
        json={
            "enabled": True,
            "consent_version": "v1.0",
            "source": "mobile_settings",
        },
    )
    assert enabled.status_code == 200, enabled.text
    enabled_payload = enabled.json()["data"]
    assert enabled_payload["enabled"] is True
    assert enabled_payload["consent_version"] == "v1.0"
    assert enabled_payload["source"] == "mobile_settings"

    disabled = client.post(
        "/v1/privacy/consent/gps",
        headers=headers,
        json={
            "enabled": False,
            "consent_version": "v1.0",
            "source": "mobile_settings",
        },
    )
    assert disabled.status_code == 200, disabled.text
    disabled_payload = disabled.json()["data"]
    assert disabled_payload["enabled"] is False

    me_response = client.get("/v1/auth/me", headers=headers)
    assert me_response.status_code == 200, me_response.text
    user_id = me_response.json()["data"]["id"]

    async def _count_audit_events() -> int:
        dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(dsn)
        try:
            return int(
                await conn.fetchval(
                    """
                    SELECT count(*)
                    FROM audit_logs
                    WHERE actor_id = $1::uuid
                      AND action = 'privacy.gps_consent.updated'
                    """,
                    uuid.UUID(user_id),
                )
                or 0
            )
        finally:
            await conn.close()

    assert asyncio.run(_count_audit_events()) == 2


def test_telemetry_batch_requires_consent_and_idempotency(client):
    register_user(client, email="privacy-telemetry-consent@example.com", password="Password123")
    tokens = login_user(client, email="privacy-telemetry-consent@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])
    now_iso = datetime.now(timezone.utc).isoformat()

    without_consent = client.post(
        "/v1/telemetry/gps/batch",
        headers={**headers, "Idempotency-Key": "telemetry-consent-idem-001"},
        json={
            "points": [
                {
                    "recorded_at": now_iso,
                    "lat": 6.37,
                    "lng": 2.43,
                    "speed_kph": 18.0,
                    "accuracy_m": 25.0,
                    "mode": "voiture",
                }
            ]
        },
    )
    assert without_consent.status_code == 403, without_consent.text
    assert without_consent.json()["error"]["code"] == ErrorCode.FORBIDDEN

    enable = client.post(
        "/v1/privacy/consent/gps",
        headers=headers,
        json={
            "enabled": True,
            "consent_version": "v1.0",
            "source": "mobile_settings",
        },
    )
    assert enable.status_code == 200, enable.text

    missing_idempotency = client.post(
        "/v1/telemetry/gps/batch",
        headers=headers,
        json={
            "points": [
                {
                    "recorded_at": now_iso,
                    "lat": 6.37,
                    "lng": 2.43,
                    "speed_kph": 18.0,
                    "accuracy_m": 25.0,
                    "mode": "voiture",
                }
            ]
        },
    )
    assert missing_idempotency.status_code == 422, missing_idempotency.text

    accepted = client.post(
        "/v1/telemetry/gps/batch",
        headers={**headers, "Idempotency-Key": "telemetry-consent-idem-002"},
        json={
            "points": [
                {
                    "recorded_at": now_iso,
                    "lat": 6.37,
                    "lng": 2.43,
                    "speed_kph": 18.0,
                    "accuracy_m": 25.0,
                    "mode": "voiture",
                }
            ]
        },
    )
    assert accepted.status_code == 200, accepted.text
    accepted_payload = accepted.json()["data"]
    assert accepted_payload["accepted_count"] == 1
    assert accepted_payload["rejected_count"] == 0
    assert accepted_payload["idempotency_replayed"] is False

    replay = client.post(
        "/v1/telemetry/gps/batch",
        headers={**headers, "Idempotency-Key": "telemetry-consent-idem-002"},
        json={
            "points": [
                {
                    "recorded_at": now_iso,
                    "lat": 6.37,
                    "lng": 2.43,
                    "speed_kph": 18.0,
                    "accuracy_m": 25.0,
                    "mode": "voiture",
                }
            ]
        },
    )
    assert replay.status_code == 200, replay.text
    replay_payload = replay.json()["data"]
    assert replay_payload["idempotency_replayed"] is True
    assert replay_payload["accepted_count"] == accepted_payload["accepted_count"]


def test_telemetry_batch_rejects_poor_accuracy_and_sanitizes_trip_hint(client):
    register_user(client, email="privacy-telemetry-quality@example.com", password="Password123")
    tokens = login_user(client, email="privacy-telemetry-quality@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    enable = client.post(
        "/v1/privacy/consent/gps",
        headers=headers,
        json={
            "enabled": True,
            "consent_version": "v1.0",
            "source": "mobile_settings",
        },
    )
    assert enable.status_code == 200, enable.text

    me_response = client.get("/v1/auth/me", headers=headers)
    assert me_response.status_code == 200, me_response.text
    user_id = me_response.json()["data"]["id"]

    now = datetime.now(timezone.utc)
    request_idempotency = "telemetry-quality-idem-001"
    response = client.post(
        "/v1/telemetry/gps/batch",
        headers={**headers, "Idempotency-Key": request_idempotency},
        json={
            "points": [
                {
                    "recorded_at": now.isoformat(),
                    "lat": 6.3701,
                    "lng": 2.4301,
                    "speed_kph": 20.0,
                    "accuracy_m": 150.0,
                    "mode": "voiture",
                    "trip_hint": "home_to_office",
                },
                {
                    "recorded_at": (now + timezone.utc.utcoffset(now)).isoformat(),
                    "lat": 6.3702,
                    "lng": 2.4302,
                    "speed_kph": 21.0,
                    "accuracy_m": 20.0,
                    "mode": "voiture",
                    "trip_hint": "john@example.com",
                },
            ]
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["accepted_count"] == 1
    assert payload["rejected_count"] == 1
    assert payload["rejection_reasons"].get("accuracy_above_threshold") == 1

    async def _fetch_inserted_trip_hint() -> tuple[str | None, str] | None:
        dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(dsn)
        try:
            row = await conn.fetchrow(
                """
                SELECT trip_hint, pseudo_device_id
                FROM gps_telemetry_raw_v1
                WHERE user_id = $1::uuid
                  AND idempotency_key = $2
                ORDER BY ingested_at DESC
                LIMIT 1
                """,
                uuid.UUID(user_id),
                request_idempotency,
            )
            if row is None:
                return None
            return row["trip_hint"], row["pseudo_device_id"]
        finally:
            await conn.close()

    persisted = asyncio.run(_fetch_inserted_trip_hint())
    assert persisted is not None
    trip_hint, pseudo_device_id = persisted
    assert trip_hint is None
    assert pseudo_device_id.startswith("pdv1_")
    assert len(pseudo_device_id) == 53


def test_telemetry_opt_out_immediately_stops_ingestion(client):
    register_user(client, email="privacy-optout@example.com", password="Password123")
    tokens = login_user(client, email="privacy-optout@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    enable = client.post(
        "/v1/privacy/consent/gps",
        headers=headers,
        json={
            "enabled": True,
            "consent_version": "v1.0",
            "source": "mobile_settings",
        },
    )
    assert enable.status_code == 200, enable.text

    disable = client.post(
        "/v1/privacy/consent/gps",
        headers=headers,
        json={
            "enabled": False,
            "consent_version": "v1.0",
            "source": "mobile_settings",
        },
    )
    assert disable.status_code == 200, disable.text

    blocked = client.post(
        "/v1/telemetry/gps/batch",
        headers={**headers, "Idempotency-Key": "telemetry-optout-idem-001"},
        json={
            "points": [
                {
                    "recorded_at": datetime.now(timezone.utc).isoformat(),
                    "lat": 6.37,
                    "lng": 2.43,
                    "speed_kph": 18.0,
                    "accuracy_m": 25.0,
                    "mode": "voiture",
                }
            ]
        },
    )
    assert blocked.status_code == 403, blocked.text
    assert blocked.json()["error"]["code"] == ErrorCode.FORBIDDEN


def test_me_trips_contract_v1_fields(client):
    register_user(client, email="contract-me-trips@example.com", password="Password123")
    tokens = login_user(client, email="contract-me-trips@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    consent = client.post(
        "/v1/privacy/consent/gps",
        headers=headers,
        json={
            "enabled": True,
            "consent_version": "v1.0",
            "source": "mobile_settings",
        },
    )
    assert consent.status_code == 200, consent.text

    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    ingestion = client.post(
        "/v1/telemetry/gps/batch",
        headers={**headers, "Idempotency-Key": "contract-me-trips-idem-001"},
        json={
            "points": [
                {
                    "recorded_at": (now - timedelta(minutes=4)).isoformat(),
                    "lat": 6.3701,
                    "lng": 2.4301,
                    "speed_kph": 19.0,
                    "accuracy_m": 10.0,
                    "mode": "voiture",
                },
                {
                    "recorded_at": (now - timedelta(minutes=3)).isoformat(),
                    "lat": 6.3703,
                    "lng": 2.4303,
                    "speed_kph": 20.0,
                    "accuracy_m": 10.0,
                    "mode": "voiture",
                },
                {
                    "recorded_at": (now - timedelta(minutes=2)).isoformat(),
                    "lat": 6.3705,
                    "lng": 2.4305,
                    "speed_kph": 21.0,
                    "accuracy_m": 10.0,
                    "mode": "voiture",
                },
            ]
        },
    )
    assert ingestion.status_code == 200, ingestion.text

    list_response = client.get("/v1/me/trips", headers=headers, params={"limit": 20})
    assert list_response.status_code == 200, list_response.text
    list_payload = list_response.json()["data"]
    assert {"items", "meta"}.issubset(list_payload.keys())

    assert list_payload["items"]
    first_trip = list_payload["items"][0]
    assert {
        "trip_id",
        "mode",
        "start_at",
        "end_at",
        "duration_s",
        "distance_m",
        "stops_count",
        "point_count",
        "origin",
        "destination",
    }.issubset(first_trip.keys())

    detail_response = client.get(f"/v1/me/trips/{first_trip['trip_id']}", headers=headers)
    assert detail_response.status_code == 200, detail_response.text
    detail_payload = detail_response.json()["data"]
    assert detail_payload["trip_id"] == first_trip["trip_id"]

    points_response = client.get(
        f"/v1/me/trips/{first_trip['trip_id']}/points",
        headers=headers,
        params={"limit": 100},
    )
    assert points_response.status_code == 200, points_response.text
    points_payload = points_response.json()["data"]
    assert {"items", "meta"}.issubset(points_payload.keys())
    assert points_payload["meta"]["count"] >= 1
    point = points_payload["items"][0]
    assert {
        "seq",
        "recorded_at",
        "raw",
        "snapped",
        "speed_kph",
        "accuracy_m",
        "match_confidence",
        "segment_key",
        "tile_key",
    }.issubset(point.keys())


def test_me_trips_requires_auth(client):
    response = client.get("/v1/me/trips")
    assert response.status_code == 401, response.text
