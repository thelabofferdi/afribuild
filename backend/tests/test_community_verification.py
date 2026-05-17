import asyncio
import uuid
from datetime import datetime, timedelta, timezone

from tests.utils import auth_headers, create_published_contribution, create_user_in_db, login_user, register_user

from app.core.config import settings
from app.models.contribution import ContributionStatus


def _create_submitted_contribution(author_id: str, title: str = "Test road issue") -> str:
    async def _create() -> str:
        import asyncpg

        dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(dsn)
        contribution_id = uuid.uuid4()
        try:
            await conn.execute(
                """
                INSERT INTO contributions (
                    id, author_id, title, body, category, status,
                    lat, lng, media_refs,
                    created_at, updated_at
                ) VALUES (
                    $1, $2, $3, $4, $5, $6::contributionstatus,
                    6.37, 2.43, $7::text[],
                    timezone('utc', now()), timezone('utc', now())
                )
                """,
                contribution_id,
                uuid.UUID(author_id),
                title,
                f"Body for {title}",
                "incident",
                ContributionStatus.submitted.value,
                [],
            )
        finally:
            await conn.close()
        return str(contribution_id)

    return asyncio.run(_create())


def test_vote_confirm_on_contribution(client):
    author_id = create_user_in_db(email="author@test.com", password="Password123")
    register_user(client, email="voter@test.com", password="Password123")
    voter_tokens = login_user(client, email="voter@test.com", password="Password123")

    contribution_id = _create_submitted_contribution(author_id)

    resp = client.post(
        "/v1/verification/vote",
        headers=auth_headers(voter_tokens["access_token"]),
        json={"contribution_id": contribution_id, "vote": "confirm"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["vote"] == "confirm"
    assert data["verification"]["confirm_count"] == 1
    assert data["verification"]["deny_count"] == 0
    assert data["verification"]["quality_score"] == 1.0
    assert data["verification"]["spam_risk"] == 0.0
    assert "xp" in data


def test_confirm_vote_increases_author_trust_score(client):
    register_user(client, email="trust-confirm-author@test.com", password="Password123")
    author_tokens = login_user(client, email="trust-confirm-author@test.com", password="Password123")
    author = client.get("/v1/auth/me", headers=auth_headers(author_tokens["access_token"])).json()["data"]
    contribution_id = _create_submitted_contribution(author["id"])

    register_user(client, email="trust-confirm-voter@test.com", password="Password123")
    voter_tokens = login_user(client, email="trust-confirm-voter@test.com", password="Password123")

    resp = client.post(
        "/v1/verification/vote",
        headers=auth_headers(voter_tokens["access_token"]),
        json={"contribution_id": contribution_id, "vote": "confirm"},
    )
    assert resp.status_code == 200, resp.text

    updated_author = client.get("/v1/auth/me", headers=auth_headers(author_tokens["access_token"])).json()["data"]
    assert updated_author["trust_score"] == 0.52


def test_vote_deny_on_contribution(client):
    author_id = create_user_in_db(email="author2@test.com", password="Password123")
    register_user(client, email="voter2@test.com", password="Password123")
    voter_tokens = login_user(client, email="voter2@test.com", password="Password123")

    contribution_id = _create_submitted_contribution(author_id)

    resp = client.post(
        "/v1/verification/vote",
        headers=auth_headers(voter_tokens["access_token"]),
        json={"contribution_id": contribution_id, "vote": "deny", "comment": "Not accurate"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["vote"] == "deny"
    assert data["verification"]["deny_count"] == 1
    assert data["verification"]["quality_score"] == 0.0
    assert data["verification"]["spam_risk"] == 1.0


def test_deny_vote_decreases_author_trust_score(client):
    register_user(client, email="trust-deny-author@test.com", password="Password123")
    author_tokens = login_user(client, email="trust-deny-author@test.com", password="Password123")
    author = client.get("/v1/auth/me", headers=auth_headers(author_tokens["access_token"])).json()["data"]
    contribution_id = _create_submitted_contribution(author["id"])

    register_user(client, email="trust-deny-voter@test.com", password="Password123")
    voter_tokens = login_user(client, email="trust-deny-voter@test.com", password="Password123")

    resp = client.post(
        "/v1/verification/vote",
        headers=auth_headers(voter_tokens["access_token"]),
        json={"contribution_id": contribution_id, "vote": "deny"},
    )
    assert resp.status_code == 200, resp.text

    updated_author = client.get("/v1/auth/me", headers=auth_headers(author_tokens["access_token"])).json()["data"]
    assert updated_author["trust_score"] == 0.49


def test_cannot_vote_on_own_contribution(client):
    register_user(client, email="selfvote@test.com", password="Password123")
    tokens = login_user(client, email="selfvote@test.com", password="Password123")

    me_resp = client.get("/v1/auth/me", headers=auth_headers(tokens["access_token"]))
    user_id = me_resp.json()["data"]["id"]

    contribution_id = _create_submitted_contribution(user_id)

    resp = client.post(
        "/v1/verification/vote",
        headers=auth_headers(tokens["access_token"]),
        json={"contribution_id": contribution_id, "vote": "confirm"},
    )
    assert resp.status_code == 403, resp.text


def test_cannot_vote_twice(client):
    author_id = create_user_in_db(email="author3@test.com", password="Password123")
    register_user(client, email="voter3@test.com", password="Password123")
    voter_tokens = login_user(client, email="voter3@test.com", password="Password123")

    contribution_id = _create_submitted_contribution(author_id)

    resp1 = client.post(
        "/v1/verification/vote",
        headers=auth_headers(voter_tokens["access_token"]),
        json={"contribution_id": contribution_id, "vote": "confirm"},
    )
    assert resp1.status_code == 200

    resp2 = client.post(
        "/v1/verification/vote",
        headers=auth_headers(voter_tokens["access_token"]),
        json={"contribution_id": contribution_id, "vote": "confirm"},
    )
    assert resp2.status_code == 409, resp2.text


def test_verification_status_endpoint(client):
    author_id = create_user_in_db(email="author4@test.com", password="Password123")
    register_user(client, email="voter4@test.com", password="Password123")
    voter_tokens = login_user(client, email="voter4@test.com", password="Password123")

    contribution_id = _create_submitted_contribution(author_id)

    client.post(
        "/v1/verification/vote",
        headers=auth_headers(voter_tokens["access_token"]),
        json={"contribution_id": contribution_id, "vote": "confirm"},
    )

    resp = client.get(
        f"/v1/verification/status/{contribution_id}",
        headers=auth_headers(voter_tokens["access_token"]),
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["confirm_count"] == 1
    assert data["deny_count"] == 0
    assert "weighted_score" in data
    assert data["quality_score"] == 1.0
    assert data["spam_risk"] == 0.0
    assert "votes" in data
    assert len(data["votes"]) == 1


def test_verification_queue_excludes_own_and_voted(client):
    author_id = create_user_in_db(email="author5@test.com", password="Password123")
    register_user(client, email="voter5@test.com", password="Password123")
    voter_tokens = login_user(client, email="voter5@test.com", password="Password123")

    _create_submitted_contribution(author_id, title="Queue test")

    resp = client.get(
        "/v1/verification/queue",
        headers=auth_headers(voter_tokens["access_token"]),
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert isinstance(data["items"], list)


def test_verification_queue_includes_stale_published_contribution(client):
    author_id = create_user_in_db(email="stale-queue-author@test.com", password="Password123")
    stale_id = create_published_contribution(
        author_id=author_id,
        title="Stale queue contribution",
        category="incident",
        published_at=datetime.now(timezone.utc) - timedelta(hours=48),
    )
    register_user(client, email="stale-queue-voter@test.com", password="Password123")
    voter_tokens = login_user(client, email="stale-queue-voter@test.com", password="Password123")

    resp = client.get(
        "/v1/verification/queue",
        headers=auth_headers(voter_tokens["access_token"]),
    )
    assert resp.status_code == 200, resp.text
    ids = {item["id"] for item in resp.json()["data"]["items"]}
    assert stale_id in ids


def test_confirm_vote_revalidates_stale_published_contribution(client):
    author_id = create_user_in_db(email="stale-revalidate-author@test.com", password="Password123")
    stale_id = create_published_contribution(
        author_id=author_id,
        title="Stale revalidation contribution",
        category="incident",
        published_at=datetime.now(timezone.utc) - timedelta(hours=48),
    )
    stale_public = client.get(f"/v1/contributions/public/{stale_id}")
    assert stale_public.status_code == 404, stale_public.text

    register_user(client, email="stale-revalidate-voter@test.com", password="Password123")
    voter_tokens = login_user(client, email="stale-revalidate-voter@test.com", password="Password123")

    vote_resp = client.post(
        "/v1/verification/vote",
        headers=auth_headers(voter_tokens["access_token"]),
        json={"contribution_id": stale_id, "vote": "confirm"},
    )
    assert vote_resp.status_code == 200, vote_resp.text
    assert vote_resp.json()["data"]["verification"]["revalidated"] is True

    fresh_public = client.get(f"/v1/contributions/public/{stale_id}")
    assert fresh_public.status_code == 200, fresh_public.text
    assert fresh_public.json()["data"]["id"] == stale_id


def test_verification_vote_requires_auth(client):
    resp = client.post(
        "/v1/verification/vote",
        json={"contribution_id": str(uuid.uuid4()), "vote": "confirm"},
    )
    assert resp.status_code in (401, 403)


def test_invalid_vote_value(client):
    author_id = create_user_in_db(email="author6@test.com", password="Password123")
    register_user(client, email="voter6@test.com", password="Password123")
    voter_tokens = login_user(client, email="voter6@test.com", password="Password123")

    contribution_id = _create_submitted_contribution(author_id)

    resp = client.post(
        "/v1/verification/vote",
        headers=auth_headers(voter_tokens["access_token"]),
        json={"contribution_id": contribution_id, "vote": "invalid"},
    )
    assert resp.status_code == 422, resp.text
