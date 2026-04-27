from datetime import datetime, timezone

from tests.utils import (
    create_published_contribution,
    create_user_in_db,
    login_user,
    register_user,
    auth_headers,
)


def test_guest_can_fetch_published_contribution(client):
    author_id = create_user_in_db(email="public-author@example.com", password="Password123")
    contribution_id = create_published_contribution(
        author_id=author_id,
        title="Published public contribution",
        category="transport",
        published_at=datetime.now(timezone.utc),
    )

    response = client.get(f"/v1/contributions/public/{contribution_id}")
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["id"] == contribution_id
    assert payload["status"] == "published"


def test_guest_gets_404_for_draft_contribution(client):
    register_user(client, email="draft-public-owner@example.com", password="Password123")
    owner_tokens = login_user(client, email="draft-public-owner@example.com", password="Password123")

    create_response = client.post(
        "/v1/contributions",
        headers=auth_headers(owner_tokens["access_token"]),
        json={
            "title": "Draft should stay hidden",
            "body": "This is not published",
            "category": "transport",
            "media_refs": [],
        },
    )
    assert create_response.status_code == 201, create_response.text
    contribution_id = create_response.json()["data"]["id"]

    response = client.get(f"/v1/contributions/public/{contribution_id}")
    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_public_contribution_returns_expected_core_fields(client):
    author_id = create_user_in_db(email="public-core-fields@example.com", password="Password123")
    contribution_id = create_published_contribution(
        author_id=author_id,
        title="Core fields visibility",
        category="safety",
        published_at=datetime.now(timezone.utc),
    )

    response = client.get(f"/v1/contributions/public/{contribution_id}")
    assert response.status_code == 200, response.text
    data = response.json()["data"]

    assert data["id"] == contribution_id
    assert "author_id" not in data
    assert data["title"] == "Core fields visibility"
    assert data["body"] == "Body for Core fields visibility"
    assert data["category"] == "safety"
    assert data["status"] == "published"
    assert isinstance(data["created_at"], str)
