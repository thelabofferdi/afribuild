from datetime import datetime, timezone

from tests.utils import create_published_contribution, create_user_in_db


def _assert_missing_auth_rejected(response):
    assert response.status_code == 401, response.text
    body = response.json()

    if isinstance(body, dict) and body.get("error"):
        assert body["error"]["code"] in {"UNAUTHORIZED", "FORBIDDEN"}
    else:
        assert body["detail"] == "Not authenticated"


def test_guest_cannot_create_contribution(client):
    response = client.post(
        "/v1/contributions",
        json={
            "title": "Guest create attempt",
            "body": "Should be rejected",
            "category": "transport",
            "lat": 6.37,
            "lng": 2.43,
            "media_refs": [],
        },
    )

    _assert_missing_auth_rejected(response)


def test_guest_cannot_create_voice_report(client):
    response = client.post(
        "/v1/contributions/voice-report",
        json={
            "audio_url": "https://example.com/audio.ogg",
            "lang": "fr",
            "category_hint": "transport",
        },
    )

    _assert_missing_auth_rejected(response)


def test_guest_cannot_create_alert_subscription(client):
    response = client.post(
        "/v1/alerts/subscriptions",
        json={
            "center_lat": 6.37,
            "center_lng": 2.43,
            "radius_m": 5000,
            "categories": ["transport"],
            "transport_mode": "voiture",
        },
    )

    _assert_missing_auth_rejected(response)


def test_guest_cannot_read_private_alerts(client):
    response = client.get("/v1/alerts")

    _assert_missing_auth_rejected(response)


def test_guest_cannot_submit_feedback_on_published_contribution(client):
    author_id = create_user_in_db(email="guest-feedback-author@example.com", password="Password123")
    contribution_id = create_published_contribution(
        author_id=author_id,
        title="Published for guest feedback auth boundary",
        published_at=datetime.now(timezone.utc),
    )

    response = client.post(
        f"/v1/contributions/{contribution_id}/feedback",
        json={"vote": "useful"},
    )

    _assert_missing_auth_rejected(response)


def test_guest_cannot_access_moderation_queue(client):
    response = client.get("/v1/moderation/queue")

    _assert_missing_auth_rejected(response)
