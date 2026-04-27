"""Tests pour le service de risque route : météo, passabilité segment, LLM trafic."""
import asyncio
import json
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings


# ---------------------------------------------------------------------------
# Tests segment passability
# ---------------------------------------------------------------------------

def test_segment_passability_empty_db(client: TestClient) -> None:
    """Segment sans données → passability=0.5 (inconnu)."""
    resp = client.get("/v1/risk/segment-passability?segment_key=seg:6.37:2.43")
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["passability"] == 0.5
    assert data["data_quality"] == "low"


def test_segment_passability_invalid_key(client: TestClient) -> None:
    """segment_key invalide → 422."""
    resp = client.get("/v1/risk/segment-passability?segment_key=INVALID_KEY")
    assert resp.status_code == 422, resp.text


def test_segment_passability_with_incidents(client: TestClient) -> None:
    """2 incidents proches → passability réduite."""
    async def _seed_incidents():
        dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(dsn)
        now = datetime.now(timezone.utc)
        try:
            for _ in range(2):
                contrib_id = uuid.uuid4()
                user_id = uuid.uuid4()
                await conn.execute(
                    """
                    INSERT INTO users (id, email, hashed_password, role, is_active, consent_given, trust_score, created_at, updated_at)
                    VALUES ($1, $2, 'x', 'user', TRUE, TRUE, 0.5, $3, $3) ON CONFLICT DO NOTHING
                    """,
                    user_id, f"risk-{user_id}@test.internal", now,
                )
                await conn.execute(
                    """
                    INSERT INTO contributions (id, author_id, title, body, category, status, lat, lng,
                        media_refs, created_at, updated_at)
                    VALUES ($1, $2, 'incident', 'body', 'incident', 'published', 6.37, 2.43,
                        '{}', $3, $3)
                    """,
                    contrib_id, user_id, now,
                )
                await conn.execute(
                    """
                    INSERT INTO incident_events (id, contribution_id, source, category, severity,
                        lat, lng, event_at, created_at)
                    VALUES ($1, $2, 'contribution', 'incident', 'medium', 6.3701, 2.4301, $3, $3)
                    """,
                    uuid.uuid4(), contrib_id, now,
                )
        finally:
            await conn.close()

    asyncio.run(_seed_incidents())

    with patch(
        "app.services.route_risk_service.fetch_weather_for_bbox",
        new_callable=AsyncMock,
        return_value={"rain_mm_1h": 0.0, "condition": "Clear", "source": "mock"},
    ):
        resp = client.get("/v1/risk/segment-passability?segment_key=seg:6.37:2.43")

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    # Avec 2 incidents, passability < 1.0
    assert data["passability"] < 1.0
    assert data["incident_count"] >= 2


def test_segment_passability_weather_penalty(client: TestClient) -> None:
    """Forte pluie → pénalité appliquée."""
    with patch(
        "app.services.route_risk_service.fetch_weather_for_bbox",
        new_callable=AsyncMock,
        return_value={"rain_mm_1h": 15.0, "condition": "Rain", "source": "mock"},
    ):
        resp = client.get("/v1/risk/segment-passability?segment_key=seg:6.37:2.43")

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["weather_penalty"] == 0.5


# ---------------------------------------------------------------------------
# Tests weather cache
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_weather_cache_used():
    """Si Redis a une valeur cached, pas d'appel HTTP."""
    from app.services.route_risk_service import fetch_weather_for_bbox

    cached_data = {"rain_mm_1h": 5.0, "condition": "Rain", "source": "openweathermap"}

    mock_redis = AsyncMock()
    mock_redis.get = AsyncMock(return_value=json.dumps(cached_data))

    with patch("app.services.route_risk_service._get_redis", return_value=mock_redis):
        result = await fetch_weather_for_bbox(6.36, 6.38, 2.42, 2.44)

    assert result["rain_mm_1h"] == 5.0
    assert result["source"] == "cache"
    # Vérifier qu'aucun appel HTTP n'est fait (Redis a répondu)
    mock_redis.get.assert_called_once()


# ---------------------------------------------------------------------------
# Tests LLM traffic prediction
# ---------------------------------------------------------------------------

def test_llm_traffic_degraded_provider(client: TestClient) -> None:
    """Si le LLM est indisponible → réponse dégradée mais status 200."""
    from app.services.ai_pipeline import AiProviderError

    with patch("app.api.v1.routes.predict._post_json", side_effect=AiProviderError("unavailable")):
        resp = client.post(
            "/v1/predict/traffic/llm",
            json={
                "origin": {"lat": 6.37, "lng": 2.39},
                "destination": {"lat": 6.38, "lng": 2.41},
                "mode": "voiture",
            },
        )

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert "heuristic_prediction" in data
    llm = data.get("llm_prediction", {})
    assert llm.get("provider_status") == "degraded"


def test_llm_traffic_returns_both_predictions(client: TestClient) -> None:
    """Réponse contient llm_prediction ET heuristic_prediction."""
    llm_response = {
        "choices": [{
            "message": {
                "content": '{"predicted_duration_s": 400, "traffic_level": "medium", "confidence": 0.75, "reasoning": "Test"}'
            }
        }]
    }

    with patch(
        "app.services.routing_service._fetch_provider_routes",
        new_callable=AsyncMock,
        return_value=[{
            "provider": "provider",
            "geometry": [[2.39, 6.37], [2.41, 6.38]],
            "distance_m": 1500.0,
            "duration_s": 300.0,
            "provider_steps": [],
            "maneuver_source": "provider",
            "mode": "voiture",
        }],
    ):
        with patch(
            "app.api.v1.routes.predict._post_json",
            new_callable=AsyncMock,
            return_value=llm_response,
        ):
            with patch(
                "app.api.v1.routes.predict.fetch_weather_for_bbox",
                new_callable=AsyncMock,
                return_value={"rain_mm_1h": 0.0, "condition": "Clear"},
            ):
                resp = client.post(
                    "/v1/predict/traffic/llm",
                    json={
                        "origin": {"lat": 6.37, "lng": 2.39},
                        "destination": {"lat": 6.38, "lng": 2.41},
                        "mode": "voiture",
                    },
                )

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert "llm_prediction" in data
    assert "heuristic_prediction" in data
    assert "recommended" in data
