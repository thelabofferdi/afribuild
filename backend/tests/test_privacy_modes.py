from datetime import datetime, timedelta, timezone

from tests.utils import auth_headers, login_user, register_user


def test_privacy_modes_roundtrip_and_legacy_gps_consent_compat(client):
    register_user(client, email="privacy-modes@example.com", password="Password123")
    tokens = login_user(client, email="privacy-modes@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    initial = client.get("/v1/privacy/modes", headers=headers)
    assert initial.status_code == 200, initial.text
    initial_payload = initial.json()["data"]
    assert initial_payload["private_tracking_enabled"] is False
    assert initial_payload["public_contribution_enabled"] is False

    updated = client.post(
        "/v1/privacy/modes",
        headers=headers,
        json={
            "private_tracking_enabled": True,
            "public_contribution_enabled": True,
            "consent_version": "v2.0",
            "source": "privacy_center",
        },
    )
    assert updated.status_code == 200, updated.text
    payload = updated.json()["data"]
    assert payload["private_tracking_enabled"] is True
    assert payload["public_contribution_enabled"] is True
    assert payload["consent_version"] == "v2.0"

    legacy = client.get("/v1/privacy/consent/gps", headers=headers)
    assert legacy.status_code == 200, legacy.text
    legacy_payload = legacy.json()["data"]
    assert legacy_payload["enabled"] is True
    assert legacy_payload["private_tracking_enabled"] is True
    assert legacy_payload["public_contribution_enabled"] is True

    disable_legacy = client.post(
        "/v1/privacy/consent/gps",
        headers=headers,
        json={
            "enabled": False,
            "consent_version": "v2.0",
            "source": "mobile_settings",
        },
    )
    assert disable_legacy.status_code == 200, disable_legacy.text

    modes_after = client.get("/v1/privacy/modes", headers=headers)
    assert modes_after.status_code == 200, modes_after.text
    modes_payload = modes_after.json()["data"]
    assert modes_payload["private_tracking_enabled"] is False
    assert modes_payload["public_contribution_enabled"] is True


def test_delete_private_data_clears_trips_and_disables_private_tracking(client):
    register_user(client, email="privacy-delete@example.com", password="Password123")
    tokens = login_user(client, email="privacy-delete@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    enable = client.post(
        "/v1/privacy/modes",
        headers=headers,
        json={
            "private_tracking_enabled": True,
            "public_contribution_enabled": False,
            "consent_version": "v2.0",
            "source": "privacy_center",
        },
    )
    assert enable.status_code == 200, enable.text

    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    ingestion = client.post(
        "/v1/telemetry/gps/batch",
        headers={**headers, "Idempotency-Key": "privacy-delete-idem-001"},
        json={
            "points": [
                {
                    "recorded_at": (now - timedelta(minutes=3)).isoformat(),
                    "lat": 6.3701,
                    "lng": 2.4301,
                    "speed_kph": 20.0,
                    "accuracy_m": 9.0,
                    "mode": "voiture",
                },
                {
                    "recorded_at": (now - timedelta(minutes=2)).isoformat(),
                    "lat": 6.3703,
                    "lng": 2.4303,
                    "speed_kph": 21.0,
                    "accuracy_m": 9.0,
                    "mode": "voiture",
                },
            ]
        },
    )
    assert ingestion.status_code == 200, ingestion.text

    trips_before = client.get("/v1/me/trips", headers=headers)
    assert trips_before.status_code == 200, trips_before.text
    assert trips_before.json()["data"]["items"]

    deleted = client.delete("/v1/me/privacy/data", headers=headers)
    assert deleted.status_code == 200, deleted.text
    deleted_payload = deleted.json()["data"]["deleted"]
    assert "gps_telemetry_raw_v1" in deleted_payload
    assert deleted_payload["gps_telemetry_raw_v1"] >= 1

    trips_after = client.get("/v1/me/trips", headers=headers)
    assert trips_after.status_code == 200, trips_after.text
    assert trips_after.json()["data"]["items"] == []

    consent_after = client.get("/v1/privacy/consent/gps", headers=headers)
    assert consent_after.status_code == 200, consent_after.text
    assert consent_after.json()["data"]["enabled"] is False
