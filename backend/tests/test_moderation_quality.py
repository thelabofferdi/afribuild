from app.models.user import UserRole
from app.core.config import settings
from tests.utils import auth_headers, create_user_in_db, login_user, register_user


def _set_user_trust(email: str, trust_score: float) -> None:
    import asyncio
    import asyncpg

    async def _update() -> None:
        dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(dsn)
        try:
            await conn.execute(
                "UPDATE users SET trust_score = $1 WHERE email = $2",
                trust_score,
                email,
            )
        finally:
            await conn.close()

    asyncio.run(_update())


def _create_recent_suspicious_contribution(author_email: str, index: int) -> None:
    import asyncio
    import asyncpg
    import uuid

    async def _create() -> None:
        dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(dsn)
        try:
            author_id = await conn.fetchval("SELECT id FROM users WHERE email = $1", author_email)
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
                    updated_at
                ) VALUES (
                    $1,
                    $2,
                    $3,
                    $4,
                    'incident',
                    'human_review'::contributionstatus,
                    6.37,
                    2.43,
                    $5::text[],
                    0.8,
                    timezone('utc', now()),
                    timezone('utc', now())
                )
                """,
                uuid.uuid4(),
                author_id,
                f"Suspicious report {index}",
                "Suspicious report body",
                [],
            )
        finally:
            await conn.close()

    asyncio.run(_create())


def _latest_cooldown_audit_for(email: str) -> dict | None:
    import asyncio
    import asyncpg
    import json

    async def _fetch() -> dict | None:
        dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(dsn)
        try:
            row = await conn.fetchrow(
                """
                SELECT a.resource_id, a.payload
                FROM audit_logs a
                JOIN users u ON u.id::text = a.resource_id
                WHERE u.email = $1
                  AND a.action = 'contribution.cooldown.rate_limited'
                ORDER BY a.created_at DESC
                LIMIT 1
                """,
                email,
            )
            if row is None:
                return None
            payload = row["payload"]
            if isinstance(payload, str):
                payload = json.loads(payload)
            return {"payload": payload}
        finally:
            await conn.close()

    return asyncio.run(_fetch())


def test_high_spam_risk_draft_submits_to_human_review(client):
    register_user(client, email="quality-owner@example.com", password="Password123")
    tokens = login_user(client, email="quality-owner@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    first = client.post(
        "/v1/contribute",
        headers=headers,
        json={
            "kind": "text",
            "title": "Route bloquee carrefour nord",
            "body": "Route bloquee au carrefour nord avec embouteillage severe",
            "category": "incident",
            "lat": 6.37,
            "lng": 2.43,
        },
    )
    assert first.status_code == 201, first.text

    duplicate = client.post(
        "/v1/contribute",
        headers=headers,
        json={
            "kind": "text",
            "title": "Route bloquee carrefour nord",
            "body": "Route bloquee au carrefour nord avec embouteillage severe",
            "category": "incident",
            "lat": 6.3702,
            "lng": 2.4302,
        },
    )
    assert duplicate.status_code == 201, duplicate.text
    contribution = duplicate.json()["data"]["contribution"]
    assert contribution["spam_risk"] == 0.7

    submitted = client.post(
        f"/v1/contributions/{contribution['id']}/submit",
        headers=headers,
    )
    assert submitted.status_code == 202, submitted.text
    assert submitted.json()["data"]["status"] == "human_review"


def test_moderation_queue_prioritizes_high_spam_human_review(client):
    register_user(client, email="queue-owner@example.com", password="Password123")
    owner_tokens = login_user(client, email="queue-owner@example.com", password="Password123")
    owner_headers = auth_headers(owner_tokens["access_token"])
    moderator_email = "queue-moderator@example.com"
    create_user_in_db(email=moderator_email, password="Password123", role=UserRole.moderator)
    moderator_tokens = login_user(client, email=moderator_email, password="Password123")

    normal = client.post(
        "/v1/contributions",
        headers=owner_headers,
        json={
            "title": "Normal moderation item",
            "body": "A normal report to moderate",
            "category": "transport",
            "media_refs": [],
        },
    )
    assert normal.status_code == 201, normal.text
    normal_id = normal.json()["data"]["id"]
    normal_submit = client.post(f"/v1/contributions/{normal_id}/submit", headers=owner_headers)
    assert normal_submit.status_code == 202, normal_submit.text
    assert normal_submit.json()["data"]["status"] == "submitted"

    seed = client.post(
        "/v1/contribute",
        headers=owner_headers,
        json={
            "kind": "text",
            "title": "Route bloquee marche ouest",
            "body": "Route bloquee au marche ouest avec trafic tres dense",
            "category": "incident",
            "lat": 6.37,
            "lng": 2.43,
        },
    )
    assert seed.status_code == 201, seed.text
    risky = client.post(
        "/v1/contribute",
        headers=owner_headers,
        json={
            "kind": "text",
            "title": "Route bloquee marche ouest",
            "body": "Route bloquee au marche ouest avec trafic tres dense",
            "category": "incident",
            "lat": 6.3701,
            "lng": 2.4301,
        },
    )
    assert risky.status_code == 201, risky.text
    risky_id = risky.json()["data"]["contribution"]["id"]
    risky_submit = client.post(f"/v1/contributions/{risky_id}/submit", headers=owner_headers)
    assert risky_submit.status_code == 202, risky_submit.text
    assert risky_submit.json()["data"]["status"] == "human_review"

    queue = client.get(
        "/v1/moderation/queue",
        headers=auth_headers(moderator_tokens["access_token"]),
        params={"limit": 10},
    )
    assert queue.status_code == 200, queue.text
    items = queue.json()["data"]["items"]
    ids = [item["contribution_id"] for item in items]
    assert ids.index(risky_id) < ids.index(normal_id)
    priorities = {item["contribution_id"]: item["priority"] for item in items}
    assert "human_review" in priorities[risky_id]["reasons"]
    assert "high_spam_risk" in priorities[risky_id]["reasons"]
    assert priorities[normal_id]["score"] == 0.0


def test_low_trust_author_submission_goes_to_human_review(client):
    email = "low-trust-owner@example.com"
    register_user(client, email=email, password="Password123")
    _set_user_trust(email, 0.2)
    tokens = login_user(client, email=email, password="Password123")
    headers = auth_headers(tokens["access_token"])

    created = client.post(
        "/v1/contributions",
        headers=headers,
        json={
            "title": "Low trust report",
            "body": "A normal-looking report from a low-trust author",
            "category": "transport",
            "media_refs": [],
        },
    )
    assert created.status_code == 201, created.text

    contribution_id = created.json()["data"]["id"]
    submitted = client.post(f"/v1/contributions/{contribution_id}/submit", headers=headers)
    assert submitted.status_code == 202, submitted.text
    assert submitted.json()["data"]["status"] == "human_review"


def test_low_trust_author_express_report_goes_to_human_review(client):
    email = "low-trust-express@example.com"
    register_user(client, email=email, password="Password123")
    _set_user_trust(email, 0.2)
    tokens = login_user(client, email=email, password="Password123")

    response = client.post(
        "/v1/contributions/express-report",
        headers=auth_headers(tokens["access_token"]),
        json={"lat": 6.37, "lng": 2.43},
    )
    assert response.status_code == 201, response.text
    assert response.json()["data"]["status"] == "human_review"


def test_low_trust_author_with_many_suspicious_reports_is_rate_limited(client):
    email = "cooldown-owner@example.com"
    register_user(client, email=email, password="Password123")
    _set_user_trust(email, 0.2)
    for index in range(3):
        _create_recent_suspicious_contribution(email, index)

    tokens = login_user(client, email=email, password="Password123")
    response = client.post(
        "/v1/contributions",
        headers=auth_headers(tokens["access_token"]),
        json={
            "title": "Cooldown report",
            "body": "This report should be temporarily rate limited",
            "category": "transport",
            "media_refs": [],
        },
    )
    assert response.status_code == 429, response.text
    assert response.json()["error"]["code"] == "RATE_LIMITED"


def test_cooldown_rate_limit_writes_audit_log(client):
    email = "cooldown-audit-owner@example.com"
    register_user(client, email=email, password="Password123")
    _set_user_trust(email, 0.2)
    for index in range(3):
        _create_recent_suspicious_contribution(email, index)

    tokens = login_user(client, email=email, password="Password123")
    response = client.post(
        "/v1/contributions",
        headers=auth_headers(tokens["access_token"]),
        json={
            "title": "Cooldown audit report",
            "body": "This report should be temporarily rate limited and audited",
            "category": "transport",
            "media_refs": [],
        },
    )
    assert response.status_code == 429, response.text

    audit = _latest_cooldown_audit_for(email)
    assert audit is not None
    payload = audit["payload"]
    assert payload["trust_score"] == 0.2
    assert payload["suspicious_count"] == 3
    assert payload["threshold"] == 3
    assert payload["lookback_hours"] == 1


def test_normal_trust_author_with_suspicious_history_is_not_rate_limited(client):
    email = "normal-trust-cooldown-owner@example.com"
    register_user(client, email=email, password="Password123")
    for index in range(3):
        _create_recent_suspicious_contribution(email, index)

    tokens = login_user(client, email=email, password="Password123")
    response = client.post(
        "/v1/contributions",
        headers=auth_headers(tokens["access_token"]),
        json={
            "title": "Normal trust report",
            "body": "Normal trust author should not be blocked by cooldown",
            "category": "transport",
            "media_refs": [],
        },
    )
    assert response.status_code == 201, response.text
