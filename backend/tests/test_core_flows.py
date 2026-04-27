from datetime import datetime, timedelta, timezone

from app.models.user import UserRole
from tests.utils import (
    auth_headers,
    create_published_contribution,
    create_user_in_db,
    login_user,
    register_user,
)


def test_contribution_create_and_submit(client):
    register_user(client, email="author@example.com", password="Password123")
    author_tokens = login_user(client, email="author@example.com", password="Password123")

    create_response = client.post(
        "/v1/contributions",
        headers=auth_headers(author_tokens["access_token"]),
        json={
            "title": "Bus stop issue",
            "body": "No shelter at stop",
            "category": "transport",
            "lat": 6.37,
            "lng": 2.43,
            "media_refs": [],
        },
    )
    assert create_response.status_code == 201, create_response.text
    contribution = create_response.json()["data"]
    assert contribution["status"] == "draft"

    submit_response = client.post(
        f"/v1/contributions/{contribution['id']}/submit",
        headers=auth_headers(author_tokens["access_token"]),
    )
    assert submit_response.status_code == 202, submit_response.text
    assert submit_response.json()["data"]["status"] == "submitted"


def test_moderation_decision_on_submitted_contribution(client):
    register_user(client, email="owner@example.com", password="Password123")
    owner_tokens = login_user(client, email="owner@example.com", password="Password123")

    moderator_email = "moderator@example.com"
    create_user_in_db(email=moderator_email, password="Password123", role=UserRole.moderator)
    moderator_tokens = login_user(client, email=moderator_email, password="Password123")

    create_response = client.post(
        "/v1/contributions",
        headers=auth_headers(owner_tokens["access_token"]),
        json={
            "title": "Road damage",
            "body": "Large pothole",
            "category": "transport",
            "media_refs": [],
        },
    )
    contribution_id = create_response.json()["data"]["id"]
    client.post(
        f"/v1/contributions/{contribution_id}/submit",
        headers=auth_headers(owner_tokens["access_token"]),
    )

    decision = client.post(
        "/v1/moderation/decisions",
        headers=auth_headers(moderator_tokens["access_token"]),
        json={
            "contribution_id": contribution_id,
            "decision": "approve",
            "reason_code": "quality_ok",
        },
    )
    assert decision.status_code == 200, decision.text
    assert decision.json()["data"]["decision"] == "approve"

    fetched = client.get(
        f"/v1/contributions/{contribution_id}",
        headers=auth_headers(owner_tokens["access_token"]),
    )
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["data"]["status"] == "published"


def test_feedback_accepts_only_published_contributions(client):
    register_user(client, email="draft-owner@example.com", password="Password123")
    owner_tokens = login_user(client, email="draft-owner@example.com", password="Password123")
    register_user(client, email="voter@example.com", password="Password123")
    voter_tokens = login_user(client, email="voter@example.com", password="Password123")

    create_response = client.post(
        "/v1/contributions",
        headers=auth_headers(owner_tokens["access_token"]),
        json={
            "title": "Unpublished point",
            "body": "Still draft",
            "category": "transport",
            "media_refs": [],
        },
    )
    contribution_id = create_response.json()["data"]["id"]

    feedback_response = client.post(
        f"/v1/contributions/{contribution_id}/feedback",
        headers=auth_headers(voter_tokens["access_token"]),
        json={"vote": "useful"},
    )
    assert feedback_response.status_code == 404, feedback_response.text
    assert feedback_response.json()["error"]["code"] == "NOT_FOUND"


def test_feedback_single_vote_per_user_per_contribution(client):
    register_user(client, email="publisher@example.com", password="Password123")
    owner_tokens = login_user(client, email="publisher@example.com", password="Password123")
    register_user(client, email="reader@example.com", password="Password123")
    voter_tokens = login_user(client, email="reader@example.com", password="Password123")

    moderator_email = "mod-feedback@example.com"
    create_user_in_db(email=moderator_email, password="Password123", role=UserRole.moderator)
    moderator_tokens = login_user(client, email=moderator_email, password="Password123")

    create_response = client.post(
        "/v1/contributions",
        headers=auth_headers(owner_tokens["access_token"]),
        json={
            "title": "Published point",
            "body": "Ready for votes",
            "category": "transport",
            "media_refs": [],
        },
    )
    contribution_id = create_response.json()["data"]["id"]
    client.post(
        f"/v1/contributions/{contribution_id}/submit",
        headers=auth_headers(owner_tokens["access_token"]),
    )
    client.post(
        "/v1/moderation/decisions",
        headers=auth_headers(moderator_tokens["access_token"]),
        json={
            "contribution_id": contribution_id,
            "decision": "approve",
            "reason_code": "published_for_test",
        },
    )

    first_vote = client.post(
        f"/v1/contributions/{contribution_id}/feedback",
        headers=auth_headers(voter_tokens["access_token"]),
        json={"vote": "useful"},
    )
    assert first_vote.status_code == 201, first_vote.text

    duplicate_vote = client.post(
        f"/v1/contributions/{contribution_id}/feedback",
        headers=auth_headers(voter_tokens["access_token"]),
        json={"vote": "not_useful"},
    )
    assert duplicate_vote.status_code == 409, duplicate_vote.text
    assert duplicate_vote.json()["error"]["code"] == "CONFLICT"


def test_feed_cursor_pagination_is_stable(client):
    register_user(client, email="feed-user@example.com", password="Password123")
    tokens = login_user(client, email="feed-user@example.com", password="Password123")
    me = client.get("/v1/auth/me", headers=auth_headers(tokens["access_token"]))
    author_id = me.json()["data"]["id"]

    now = datetime.now(timezone.utc)
    created_ids = {
        create_published_contribution(author_id=author_id, title="A", published_at=now),
        create_published_contribution(author_id=author_id, title="B", published_at=now),
        create_published_contribution(author_id=author_id, title="C", published_at=now - timedelta(minutes=1)),
        create_published_contribution(author_id=author_id, title="D", published_at=now - timedelta(minutes=2)),
    }

    seen: list[str] = []
    cursor: str | None = None

    for _ in range(4):
        params = {"limit": 2}
        if cursor:
            params["cursor"] = cursor

        response = client.get(
            "/v1/feed",
            params=params,
            headers=auth_headers(tokens["access_token"]),
        )
        assert response.status_code == 200, response.text

        payload = response.json()["data"]
        items = payload["items"]
        seen.extend([item["id"] for item in items])

        cursor = payload["meta"]["next_cursor"]
        if not cursor:
            break

    assert len(seen) == len(set(seen))
    assert set(seen) == created_ids
