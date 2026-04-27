import app.api.v1.routes.contributions as contribution_routes
from tests.utils import auth_headers, login_user, register_user


def test_voice_report_creates_structured_draft(client, monkeypatch):
    register_user(client, email="voice-user@example.com", password="Password123")
    tokens = login_user(client, email="voice-user@example.com", password="Password123")

    async def fake_transcribe(audio_url: str, lang: str) -> str:
        assert audio_url == "s3://bucket/audio.ogg"
        assert lang == "fon"
        return "Un gros embouteillage a Akpakpa"

    async def fake_extract(transcript: str, category_hint: str | None) -> dict:
        assert "embouteillage" in transcript
        assert category_hint == "transport"
        return {
            "incident_type": "incident",
            "severity": "high",
            "summary": "Embouteillage important a Akpakpa",
            "inferred_location": {"lat": 6.38, "lng": 2.45},
            "missing_fields": [],
            "confidence": 0.88,
        }

    monkeypatch.setattr(contribution_routes, "transcribe_audio", fake_transcribe)
    monkeypatch.setattr(contribution_routes, "extract_voice_report", fake_extract)

    response = client.post(
        "/v1/contributions/voice-report",
        headers=auth_headers(tokens["access_token"]),
        json={
            "audio_url": "s3://bucket/audio.ogg",
            "lang": "fon",
            "category_hint": "transport",
        },
    )
    assert response.status_code == 201, response.text

    payload = response.json()["data"]
    assert payload["contribution"]["status"] == "draft"
    assert payload["contribution"]["media_refs"] == ["s3://bucket/audio.ogg"]
    assert payload["suggested"]["provider_status"] == "ok"
    assert payload["suggested"]["severity"] == "high"
    assert payload["suggested"]["confidence"] == 0.88
    assert payload["suggested"]["confidence_score"] == 0.88
    assert payload["suggested"]["geo_hint"] == {"lat": 6.38, "lng": 2.45}
    assert payload["confirmed"] == {
        "title": None,
        "body": None,
        "category": "transport",
        "lat": None,
        "lng": None,
    }


def test_voice_report_handles_provider_failure(client, monkeypatch):
    register_user(client, email="voice-fallback@example.com", password="Password123")
    tokens = login_user(client, email="voice-fallback@example.com", password="Password123")

    async def failing_transcribe(audio_url: str, lang: str) -> str:
        raise RuntimeError("provider down")

    monkeypatch.setattr(contribution_routes, "transcribe_audio", failing_transcribe)

    response = client.post(
        "/v1/contributions/voice-report",
        headers=auth_headers(tokens["access_token"]),
        json={"audio_url": "s3://bucket/audio2.ogg", "lang": "fon"},
    )
    assert response.status_code == 201, response.text

    payload = response.json()["data"]
    assert payload["contribution"]["status"] == "draft"
    assert payload["suggested"]["provider_status"] == "degraded"
    assert "transcript" in payload["suggested"]["missing_fields"]
    assert payload["suggested"]["confidence_score"] <= 0.5
    assert payload["suggested"]["geo_hint"] == {"lat": None, "lng": None}
    assert payload["confirmed"] == {
        "title": None,
        "body": None,
        "category": None,
        "lat": None,
        "lng": None,
    }


def test_photo_report_partial_extraction(client, monkeypatch):
    register_user(client, email="photo-user@example.com", password="Password123")
    tokens = login_user(client, email="photo-user@example.com", password="Password123")

    async def fake_extract(media_ref: str, note: str | None, category_hint: str | None) -> dict:
        assert media_ref == "contributions/u1/picture.jpg"
        return {
            "incident_type": "road_damage",
            "severity": "medium",
            "summary": "Nid de poule profond",
            "inferred_location": {"lat": None, "lng": None},
            "missing_fields": ["location"],
            "confidence": 0.64,
        }

    monkeypatch.setattr(contribution_routes, "extract_photo_report", fake_extract)

    response = client.post(
        "/v1/contributions/photo-report",
        headers=auth_headers(tokens["access_token"]),
        json={
            "media_ref": "contributions/u1/picture.jpg",
            "note": "Panneau absent",
            "category_hint": "transport",
        },
    )
    assert response.status_code == 201, response.text

    payload = response.json()["data"]
    assert payload["contribution"]["status"] == "draft"
    assert payload["suggested"]["provider_status"] == "ok"
    assert "location" in payload["suggested"]["missing_fields"]
    assert payload["suggested"]["confidence"] == 0.64
    assert payload["suggested"]["confidence_score"] == 0.64
    assert payload["suggested"]["geo_hint"] == {"lat": None, "lng": None}
    assert payload["confirmed"] == {
        "title": None,
        "body": None,
        "category": "transport",
        "lat": None,
        "lng": None,
    }
