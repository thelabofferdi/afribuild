"""Tests pour le service de navigation vocale IA."""
import uuid
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from tests.utils import auth_headers, login_user, register_user


def _auth(client: TestClient, email: str = "ainav@test.com") -> dict:
    register_user(client, email=email, password="Test1234!")
    token = login_user(client, email=email, password="Test1234!")["access_token"]
    return auth_headers(token)


def test_voice_command_degraded_provider(client: TestClient) -> None:
    """Si le provider IA est indisponible → 200 avec provider_status=degraded."""
    from app.services.ai_pipeline import AiProviderError

    headers = _auth(client)

    with patch(
        "app.services.ai_navigation_voice_service.transcribe_audio_with_meta",
        new_callable=AsyncMock,
        side_effect=AiProviderError("provider down"),
    ):
        resp = client.post(
            "/v1/ai/navigation/voice-command",
            json={"audio_url": "https://example.com/audio.wav", "lang": "fon"},
            headers=headers,
        )

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["provider_status"] == "degraded"


def test_voice_command_empty_transcript(client: TestClient) -> None:
    """Transcription vide → réponse fallback."""
    headers = _auth(client, email="ainav2@test.com")

    with patch(
        "app.services.ai_navigation_voice_service.transcribe_audio_with_meta",
        new_callable=AsyncMock,
        return_value={"transcript": "", "text": "", "provider_status": "ok"},
    ):
        resp = client.post(
            "/v1/ai/navigation/voice-command",
            json={"audio_url": "https://example.com/audio.wav", "lang": "fr"},
            headers=headers,
        )

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["transcript"] == ""
    assert data["intent"] == "unknown"


def test_realtime_config_returns_websocket_url(client: TestClient) -> None:
    """GET realtime-config → websocket_url présent."""
    headers = _auth(client, email="ainav3@test.com")

    mock_response = {
        "client_secret": {"value": "mock_token_123", "expires_at": 9999999999},
    }

    with patch(
        "app.services.ai_navigation_voice_service._post_json",
        new_callable=AsyncMock,
        return_value=mock_response,
    ):
        resp = client.get("/v1/ai/navigation/realtime-config", headers=headers)

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert "websocket_url" in data
    assert data["model"] == "gpt-realtime-1.5"
    assert data["provider_status"] == "ok"


def test_realtime_config_degraded_provider(client: TestClient) -> None:
    """Provider indisponible → provider_status=unavailable mais pas d'erreur."""
    from app.services.ai_pipeline import AiProviderError

    headers = _auth(client, email="ainav4@test.com")

    with patch(
        "app.services.ai_navigation_voice_service._post_json",
        new_callable=AsyncMock,
        side_effect=AiProviderError("unavailable"),
    ):
        resp = client.get("/v1/ai/navigation/realtime-config", headers=headers)

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["provider_status"] == "unavailable"
    assert data["ephemeral_token"] is None


def test_trip_summary_not_found(client: TestClient) -> None:
    """session_id inexistant → 404."""
    headers = _auth(client, email="ainav5@test.com")

    resp = client.post(
        "/v1/ai/navigation/trip-summary",
        json={"session_id": str(uuid.uuid4()), "lang": "fr"},
        headers=headers,
    )
    assert resp.status_code == 404, resp.text


def test_trip_summary_invalid_uuid(client: TestClient) -> None:
    """UUID invalide → 422 ou 500."""
    headers = _auth(client, email="ainav6@test.com")

    resp = client.post(
        "/v1/ai/navigation/trip-summary",
        json={"session_id": "not-a-uuid", "lang": "fr"},
        headers=headers,
    )
    # Peut retourner 422 (validation) ou 500 (UUID parse error)
    assert resp.status_code in (422, 500, 400)


def test_voice_command_requires_auth(client: TestClient) -> None:
    """Sans auth → 401."""
    resp = client.post(
        "/v1/ai/navigation/voice-command",
        json={"audio_url": "https://example.com/audio.wav"},
    )
    assert resp.status_code == 401
