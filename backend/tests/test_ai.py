import app.api.v1.routes.ai as ai_routes
import pytest

from app.services import ai_pipeline
from app.services.ai_pipeline import _normalize_tts_lang, _prepare_tts_text, synthesize_speech_with_meta
from tests.utils import auth_headers, login_user, register_user


def test_ai_tts_uses_mocked_provider(client, monkeypatch):
    register_user(client, email="ai-user@example.com", password="Password123")
    tokens = login_user(client, email="ai-user@example.com", password="Password123")

    async def fake_synthesize_speech_with_meta(text: str, lang: str) -> dict:
        assert text == "Bonjour"
        assert lang == "fon"
        return {
            "audio_url": "https://example.test/audio.mp3",
            "lang": lang,
            "provider_status": "ok",
            "fallback_stage": "primary",
            "engine": "afri-voice-tts",
            "audio_kind": "remote_url",
        }

    monkeypatch.setattr(ai_routes, "synthesize_speech_with_meta", fake_synthesize_speech_with_meta)

    response = client.post(
        "/v1/ai/tts",
        headers=auth_headers(tokens["access_token"]),
        json={"text": "Bonjour", "lang": "fon"},
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["audio_url"] == "https://example.test/audio.mp3"
    assert payload["lang"] == "fon"
    assert payload["provider_status"] == "ok"
    assert payload["fallback_stage"] == "primary"
    assert payload["engine"] == "afri-voice-tts"


def test_ai_tts_accepts_legacy_language_field(client, monkeypatch):
    register_user(client, email="ai-language-user@example.com", password="Password123")
    tokens = login_user(client, email="ai-language-user@example.com", password="Password123")

    async def fake_synthesize_speech_with_meta(text: str, lang: str) -> dict:
        assert text == "Turn left"
        assert lang == "en"
        return {
            "audio_url": "https://example.test/en.mp3",
            "lang": lang,
            "provider_status": "ok",
            "fallback_stage": "primary",
            "engine": "mock-tts",
            "audio_kind": "remote_url",
        }

    monkeypatch.setattr(ai_routes, "synthesize_speech_with_meta", fake_synthesize_speech_with_meta)

    response = client.post(
        "/v1/ai/tts",
        headers=auth_headers(tokens["access_token"]),
        json={"text": "Turn left", "language": "en"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["lang"] == "en"


def test_tts_lang_normalization():
    assert _normalize_tts_lang("fr") == "fr"
    assert _normalize_tts_lang("fr-FR") == "fr"
    assert _normalize_tts_lang("en-US") == "en"
    assert _normalize_tts_lang("fongbe") == "fon"
    assert _normalize_tts_lang(None) == "fon"


@pytest.mark.asyncio
async def test_tts_text_preparation_is_single_language_for_core_navigation_phrases():
    french = await _prepare_tts_text("Tournez a gauche sur Avenue Steinmetz", "fr")
    english = await _prepare_tts_text("Tournez a gauche sur Avenue Steinmetz", "en")
    fon = await _prepare_tts_text("turn left signifie tourner a gauche", "fon")

    assert french["tts_text"] == "Tournez a gauche sur Avenue Steinmetz"
    assert english["tts_text"] == "Turn left on Avenue Steinmetz"
    assert fon["tts_text"] == "Trɔ́ si agbámɛ́ɔtɔ́"
    assert "signifie" not in fon["tts_text"].lower()
    assert "means" not in english["tts_text"].lower()


@pytest.mark.asyncio
async def test_tts_afri_voice_uses_language_and_audio_url(monkeypatch):
    calls = []

    async def fake_post_json(path: str, payload: dict, **kwargs) -> dict:
        _ = kwargs
        calls.append((path, payload))
        assert path == "/audio/afri-voice/tts"
        assert payload["language"] == "fon"
        return {"audio_url": "https://example.test/fon.mp3"}

    monkeypatch.setattr(ai_pipeline, "_post_json", fake_post_json)
    monkeypatch.setattr(ai_pipeline, "observe_tts_synthesis_latency", lambda **kwargs: None)

    result = await synthesize_speech_with_meta("Continuez tout droit", "fon")

    assert calls
    assert result["audio_url"] == "https://example.test/fon.mp3"
    assert result["provider_status"] == "ok"
    assert result["fallback_stage"] == "primary"
    assert result["engine"] == "afri-voice-tts"


def test_ai_asr_uses_mocked_provider(client, monkeypatch):
    register_user(client, email="ai-asr-user@example.com", password="Password123")
    tokens = login_user(client, email="ai-asr-user@example.com", password="Password123")

    async def fake_transcribe_audio_with_meta(audio_url: str, lang: str) -> dict:
        assert audio_url == "https://example.test/input.mp3"
        assert lang == "fon"
        return {
            "text": "Bonjour le monde",
            "lang": lang,
            "provider_status": "ok",
            "fallback_stage": "primary",
            "engine": "afri-asr",
        }

    monkeypatch.setattr(ai_routes, "transcribe_audio_with_meta", fake_transcribe_audio_with_meta)

    response = client.post(
        "/v1/ai/asr",
        headers=auth_headers(tokens["access_token"]),
        json={"audio_url": "https://example.test/input.mp3", "lang": "fon"},
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["text"] == "Bonjour le monde"
    assert payload["provider_status"] == "ok"


def test_ai_voice_intake_endpoint(client, monkeypatch):
    register_user(client, email="ai-intake-user@example.com", password="Password123")
    tokens = login_user(client, email="ai-intake-user@example.com", password="Password123")

    async def fake_voice_intake(**kwargs):
        assert kwargs["transcript"] == "Accident vers le carrefour"
        return {
            "transcript": kwargs["transcript"],
            "asr": {"used": False, "status": "not_used", "lang": kwargs["lang"]},
            "draft_contribution": {
                "title": "Accident vers le carrefour",
                "body": "Accident vers le carrefour",
                "category": "incident",
                "lat": kwargs["lat"],
                "lng": kwargs["lng"],
            },
            "confidence_score": 0.82,
            "provider_status": "ok",
            "missing_fields": [],
            "next_questions": [],
        }

    monkeypatch.setattr(ai_routes, "voice_intake", fake_voice_intake)

    response = client.post(
        "/v1/ai/contribution/voice-intake",
        headers=auth_headers(tokens["access_token"]),
        json={
            "transcript": "Accident vers le carrefour",
            "lang": "fr",
            "lat": 6.37,
            "lng": 2.43,
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["provider_status"] == "ok"
    assert data["draft_contribution"]["category"] == "incident"


def test_ai_navigation_intent_and_quality_check(client):
    register_user(client, email="ai-intent-user@example.com", password="Password123")
    tokens = login_user(client, email="ai-intent-user@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    intent = client.post(
        "/v1/ai/navigation/intent",
        headers=headers,
        json={"utterance": "recalcule le trajet", "context": {"session_id": "abc"}},
    )
    assert intent.status_code == 200, intent.text
    assert intent.json()["data"]["intent"] == "reroute"

    quality = client.post(
        "/v1/ai/contribution/quality-check",
        headers=headers,
        json={
            "title": "Route bloquee a Akpakpa",
            "body": "Un camion bloque la voie depuis 30 minutes, circulation tres dense.",
            "category": "incident",
            "lat": 6.37,
            "lng": 2.43,
            "media_refs": ["contributions/a.jpg"],
        },
    )
    assert quality.status_code == 200, quality.text
    assert quality.json()["data"]["ready_for_submit"] is True


def test_ai_route_summary_translate_photo_and_dedupe(client, monkeypatch):
    register_user(client, email="ai-rich-user@example.com", password="Password123")
    tokens = login_user(client, email="ai-rich-user@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    summary = client.post(
        "/v1/ai/navigation/route-summary",
        headers=headers,
        json={
            "alternatives": [
                {"score": 0.92, "duration_s": 300.0, "distance_m": 2100.0, "penalty_reasons": []},
                {"score": 0.75, "duration_s": 280.0, "distance_m": 2200.0, "penalty_reasons": ["incident"]},
            ],
            "signals_on_route": [{"category": "incident"}],
        },
    )
    assert summary.status_code == 200, summary.text
    assert "Itineraire recommande" in summary.json()["data"]["summary_short"]

    async def fake_translate_text(**kwargs):
        assert kwargs["target_lang"] == "en"
        return {
            "translated_text": "Road blocked near market",
            "source_lang": "fr",
            "target_lang": "en",
            "provider_status": "ok",
        }

    async def fake_photo_analyze(**kwargs):
        assert kwargs["media_ref"] == "contributions/photo1.jpg"
        return {
            "media_ref": kwargs["media_ref"],
            "scene_type": "incident",
            "severity_hint": "medium",
            "summary": "Route partially blocked",
            "detected_objects": ["route", "car"],
            "confidence": 0.81,
            "provider_status": "ok",
        }

    async def fake_deduplicate_contribution(db, **kwargs):
        _ = db
        assert kwargs["title"] == "Route bloquee"
        return {
            "is_duplicate": True,
            "threshold": kwargs["threshold"],
            "similar_reports": [{"contribution_id": "x", "score": 0.93}],
            "merge_suggestion": "merge_with_existing",
            "query": {"title": kwargs["title"]},
        }

    monkeypatch.setattr(ai_routes, "translate_text", fake_translate_text)
    monkeypatch.setattr(ai_routes, "assistant_analyze_photo", fake_photo_analyze)
    monkeypatch.setattr(ai_routes, "deduplicate_contribution", fake_deduplicate_contribution)

    translate = client.post(
        "/v1/ai/translate",
        headers=headers,
        json={"text": "Route bloquee pres du marche", "source_lang": "fr", "target_lang": "en"},
    )
    assert translate.status_code == 200, translate.text
    assert translate.json()["data"]["translated_text"] == "Road blocked near market"

    photo = client.post(
        "/v1/ai/photo/analyze",
        headers=headers,
        json={"media_ref": "contributions/photo1.jpg", "note": "camion au milieu", "category_hint": "incident"},
    )
    assert photo.status_code == 200, photo.text
    assert photo.json()["data"]["scene_type"] == "incident"

    dedupe = client.post(
        "/v1/ai/contribution/deduplicate",
        headers=headers,
        json={"title": "Route bloquee", "body": "Camion renverse", "category": "incident", "threshold": 0.8},
    )
    assert dedupe.status_code == 200, dedupe.text
    assert dedupe.json()["data"]["is_duplicate"] is True
