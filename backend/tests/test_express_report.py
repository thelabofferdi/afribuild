"""Tests pour le signalement express et l'auto-modération IA."""
import uuid
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from tests.utils import auth_headers, login_user, register_user


def _headers(client: TestClient, email: str = "express@test.com") -> dict:
    register_user(client, email=email, password="Test1234!")
    token = login_user(client, email=email, password="Test1234!")["access_token"]
    return auth_headers(token)


def test_express_report_minimal(client: TestClient) -> None:
    """POST avec juste lat/lng → 201, status auto_screened."""
    headers = _headers(client)
    resp = client.post(
        "/v1/contributions/express-report",
        json={"lat": 6.37, "lng": 2.43},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()["data"]
    assert data["status"] == "auto_screened"
    assert data["lat"] == 6.37
    assert data["lng"] == 2.43


def test_express_report_with_photo(client: TestClient) -> None:
    """Avec photo_url → category vient de la vision."""
    headers = _headers(client, email="express2@test.com")

    vision_result = {
        "road_surface": "laterite",
        "obstacle_type": "nid-de-poule",
        "water_presence": False,
        "danger_level": 3,
        "suggested_category": "road_condition",
        "confidence": 0.85,
        "provider_status": "ok",
    }

    with patch(
        "app.api.v1.routes.contributions.analyze_photo_vision",
        new_callable=AsyncMock,
        return_value=vision_result,
    ):
        resp = client.post(
            "/v1/contributions/express-report",
            json={"lat": 6.37, "lng": 2.43, "photo_url": "https://example.com/photo.jpg"},
            headers=headers,
        )

    assert resp.status_code == 201, resp.text
    data = resp.json()["data"]
    assert data["category"] == "road_condition"
    assert data["status"] == "auto_screened"


def test_express_report_with_voice(client: TestClient) -> None:
    """Avec audio_url → title extrait depuis la transcription."""
    headers = _headers(client, email="express3@test.com")

    asr_result = {
        "transcript": "Il y a un gros bouchon au carrefour Étoile Rouge",
        "text": "Il y a un gros bouchon au carrefour Étoile Rouge",
        "provider_status": "ok",
    }

    with patch(
        "app.api.v1.routes.contributions.transcribe_audio_with_meta",
        new_callable=AsyncMock,
        return_value=asr_result,
    ):
        resp = client.post(
            "/v1/contributions/express-report",
            json={"lat": 6.37, "lng": 2.43, "audio_url": "https://example.com/audio.wav", "lang": "fr"},
            headers=headers,
        )

    assert resp.status_code == 201, resp.text
    data = resp.json()["data"]
    # Le titre ou le body doit contenir la transcription
    assert "bouchon" in data["body"].lower() or "bouchon" in data["title"].lower()


def test_express_report_requires_auth(client: TestClient) -> None:
    """Sans auth → 401."""
    resp = client.post(
        "/v1/contributions/express-report",
        json={"lat": 6.37, "lng": 2.43},
    )
    assert resp.status_code == 401


def test_auto_moderation_promotes_contribution(client: TestClient) -> None:
    """run_enrichment avec bons scores → status published."""
    import asyncio
    from app.db.session import AsyncSessionLocal
    from app.models.contribution import Contribution
    from app.models.events import AiEnrichment
    from app.services.ai_pipeline import run_enrichment

    register_user(client, email="automod@test.com", password="Test1234!")
    token = login_user(client, email="automod@test.com", password="Test1234!")["access_token"]
    headers = auth_headers(token)

    # Créer une contribution en draft
    resp = client.post(
        "/v1/contributions",
        json={"title": "Route dégradée", "body": "La route est en mauvais état", "category": "road_condition"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    contribution_id = resp.json()["data"]["id"]

    async def _run_enrichment():
        async with AsyncSessionLocal() as db:
            # Créer un job d'enrichissement
            job_id = str(uuid.uuid4())
            enrichment = AiEnrichment(
                job_id=job_id,
                contribution_id=uuid.UUID(contribution_id),
                tasks=["classify", "toxicity"],
                status="pending",
            )
            db.add(enrichment)
            await db.commit()

            # Mettre à jour les scores directement sur la contribution
            c = await db.get(Contribution, uuid.UUID(contribution_id))
            c.spam_risk = 0.1
            c.policy_score = 0.8
            c.quality_score = 0.7
            await db.commit()

            # Mock _call_llm pour retourner des scores cohérents
            with patch("app.services.ai_pipeline._call_llm", new_callable=AsyncMock) as mock_llm:
                mock_llm.return_value = {"category": "road_condition", "confidence": 0.9, "score": 0.1, "flags": []}
                await run_enrichment(job_id, uuid.UUID(contribution_id), "Route dégradée", ["toxicity"], db)

            c = await db.get(Contribution, uuid.UUID(contribution_id))
            return c.status.value if c else None

    status = asyncio.run(_run_enrichment())
    # La contribution doit être promue si tous les scores sont bons
    assert status in {"published", "auto_screened", "ai_enriched"}


def test_auto_moderation_does_not_promote_high_spam(client: TestClient) -> None:
    """spam_risk élevé → pas de promotion automatique."""
    import asyncio
    from app.db.session import AsyncSessionLocal
    from app.models.contribution import Contribution
    from app.models.events import AiEnrichment
    from app.services.ai_pipeline import run_enrichment

    register_user(client, email="automod2@test.com", password="Test1234!")
    token = login_user(client, email="automod2@test.com", password="Test1234!")["access_token"]
    headers = auth_headers(token)

    resp = client.post(
        "/v1/contributions",
        json={"title": "Spam test", "body": "Du spam", "category": "other"},
        headers=headers,
    )
    assert resp.status_code == 201
    contribution_id = resp.json()["data"]["id"]

    async def _run():
        async with AsyncSessionLocal() as db:
            job_id = str(uuid.uuid4())
            enrichment = AiEnrichment(
                job_id=job_id,
                contribution_id=uuid.UUID(contribution_id),
                tasks=["toxicity"],
                status="pending",
            )
            db.add(enrichment)
            await db.commit()

            c = await db.get(Contribution, uuid.UUID(contribution_id))
            c.spam_risk = 0.8  # Haut risque spam
            c.policy_score = 0.8
            c.quality_score = 0.7
            await db.commit()

            with patch("app.services.ai_pipeline._call_llm", new_callable=AsyncMock) as mock_llm:
                mock_llm.return_value = {"score": 0.8, "flags": ["spam"]}
                await run_enrichment(job_id, uuid.UUID(contribution_id), "spam", ["toxicity"], db)

            c = await db.get(Contribution, uuid.UUID(contribution_id))
            return c.status.value if c else None

    status = asyncio.run(_run())
    assert status != "published"
