import asyncio
import hashlib
import json
import uuid

import asyncpg

import app.api.v1.routes.partner as partner_routes
from app.core.config import settings
from app.models.user import UserRole
from tests.utils import auth_headers, create_user_in_db, login_user, register_user


def _seed_partner_city_data(*, author_id: str) -> None:
    async def _seed() -> None:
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
                    spam_risk,
                    created_at,
                    updated_at,
                    published_at
                ) VALUES (
                    $1,
                    $2,
                    'Sensitive author report',
                    'Should only appear through aggregate outputs',
                    'incident',
                    'published'::contributionstatus,
                    6.37,
                    2.43,
                    $3::text[],
                    0.8,
                    timezone('utc', now()),
                    timezone('utc', now()),
                    timezone('utc', now())
                )
                """,
                contribution_id,
                uuid.UUID(author_id),
                [],
            )
            await conn.execute(
                """
                INSERT INTO alert_events (
                    id,
                    contribution_id,
                    source,
                    category,
                    severity,
                    lat,
                    lng,
                    payload,
                    created_at
                ) VALUES (
                    $1,
                    $2,
                    'contribution.published',
                    'incident',
                    'high',
                    6.37,
                    2.43,
                    $3::jsonb,
                    timezone('utc', now())
                )
                """,
                uuid.uuid4(),
                contribution_id,
                json.dumps({"status": "published"}),
            )
        finally:
            await conn.close()

    asyncio.run(_seed())


def _partner_audit_events() -> list[dict]:
    async def _fetch() -> list[dict]:
        dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(dsn)
        try:
            rows = await conn.fetch(
                """
                SELECT action, resource_id, payload
                FROM audit_logs
                WHERE resource_type = 'partner_api'
                ORDER BY created_at ASC, id ASC
                """
            )
            output = []
            for row in rows:
                payload = row["payload"]
                if isinstance(payload, str):
                    payload = json.loads(payload)
                output.append({"action": row["action"], "resource_id": row["resource_id"], "payload": payload})
            return output
        finally:
            await conn.close()

    return asyncio.run(_fetch())


def test_partner_alerts_summary_requires_valid_api_key(client, monkeypatch):
    monkeypatch.setattr(partner_routes.settings, "PARTNER_API_KEYS", "partner-test-key")

    missing = client.get("/v1/partner/alerts/summary")
    assert missing.status_code == 401, missing.text

    invalid = client.get("/v1/partner/alerts/summary", headers={"X-Partner-Api-Key": "bad-key"})
    assert invalid.status_code == 401, invalid.text


def test_partner_alerts_summary_returns_aggregates_without_personal_data(client, monkeypatch):
    monkeypatch.setattr(partner_routes.settings, "PARTNER_API_KEYS", "partner-test-key")
    author_id = create_user_in_db(email="partner-author@example.com", password="Password123")
    _seed_partner_city_data(author_id=author_id)

    response = client.get(
        "/v1/partner/alerts/summary",
        headers={"X-Partner-Api-Key": "partner-test-key"},
        params={"min_lat": 6.3, "max_lat": 6.5, "min_lng": 2.3, "max_lng": 2.5},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] == 1
    assert data["by_category"] == [{"category": "incident", "count": 1}]
    assert data["by_severity"] == [{"severity": "high", "count": 1}]

    serialized = json.dumps(data)
    assert "partner-author@example.com" not in serialized
    assert str(author_id) not in serialized
    assert "author_id" not in serialized

    audits = _partner_audit_events()
    assert audits
    key_hash = hashlib.sha256("partner-test-key".encode("utf-8")).hexdigest()
    assert audits[-1]["action"] == "partner.alerts.summary.read"
    assert audits[-1]["resource_id"] == key_hash
    assert audits[-1]["payload"]["partner_key_hash"] == key_hash
    assert "partner-test-key" not in json.dumps(audits[-1])


def test_partner_alerts_summary_enforces_daily_quota(client, monkeypatch):
    monkeypatch.setattr(partner_routes.settings, "PARTNER_API_KEYS", "quota-key")
    monkeypatch.setattr(partner_routes.settings, "PARTNER_DAILY_QUOTA", 1)

    first = client.get("/v1/partner/alerts/summary", headers={"X-Partner-Api-Key": "quota-key"})
    assert first.status_code == 200, first.text

    second = client.get("/v1/partner/alerts/summary", headers={"X-Partner-Api-Key": "quota-key"})
    assert second.status_code == 429, second.text
    assert second.json()["error"]["code"] == "RATE_LIMITED"

    audits = _partner_audit_events()
    assert [row["action"] for row in audits] == [
        "partner.alerts.summary.read",
        "partner.quota.rate_limited",
    ]
    assert "quota-key" not in json.dumps(audits)


def test_city_reports_summary_requires_moderator_or_admin(client):
    no_auth = client.get("/v1/city/reports/summary")
    assert no_auth.status_code == 401, no_auth.text

    register_user(client, email="city-user@example.com", password="Password123")
    user_tokens = login_user(client, email="city-user@example.com", password="Password123")

    forbidden = client.get("/v1/city/reports/summary", headers=auth_headers(user_tokens["access_token"]))
    assert forbidden.status_code == 403, forbidden.text


def test_city_reports_summary_returns_aggregates_without_personal_data(client):
    author_id = create_user_in_db(email="city-author@example.com", password="Password123")
    moderator_email = "city-moderator@example.com"
    create_user_in_db(email=moderator_email, password="Password123", role=UserRole.moderator)
    moderator_tokens = login_user(client, email=moderator_email, password="Password123")
    _seed_partner_city_data(author_id=author_id)

    response = client.get(
        "/v1/city/reports/summary",
        headers=auth_headers(moderator_tokens["access_token"]),
        params={"min_lat": 6.3, "max_lat": 6.5, "min_lng": 2.3, "max_lng": 2.5},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] == 1
    assert data["suspect_count"] == 1
    assert data["by_category"] == [{"category": "incident", "count": 1}]
    assert data["by_status"] == [{"status": "published", "count": 1}]

    serialized = json.dumps(data)
    assert "city-author@example.com" not in serialized
    assert str(author_id) not in serialized
    assert "author_id" not in serialized
