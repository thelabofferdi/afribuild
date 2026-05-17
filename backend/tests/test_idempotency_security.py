from tests.utils import auth_headers, login_user, register_user


def test_contributions_idempotency_key_is_scoped_per_user(client):
    register_user(client, email="idem-owner@example.com", password="Password123")
    owner_tokens = login_user(client, email="idem-owner@example.com", password="Password123")
    register_user(client, email="idem-attacker@example.com", password="Password123")
    attacker_tokens = login_user(client, email="idem-attacker@example.com", password="Password123")

    key = "shared-idempotency-key"
    create_response = client.post(
        "/v1/contributions",
        headers={**auth_headers(owner_tokens["access_token"]), "Idempotency-Key": key},
        json={
            "title": "Owner private contribution",
            "body": "This response must not be replayed to another user",
            "category": "transport",
            "media_refs": [],
        },
    )
    assert create_response.status_code == 201, create_response.text

    replay_response = client.post(
        "/v1/contributions",
        headers={**auth_headers(attacker_tokens["access_token"]), "Idempotency-Key": key},
        json={
            "title": "Attacker replay attempt",
            "body": "Should not see owner data",
            "category": "transport",
            "media_refs": [],
        },
    )
    assert replay_response.status_code == 201, replay_response.text
    assert replay_response.json()["data"]["title"] == "Attacker replay attempt"
    assert "Owner private contribution" not in replay_response.text


def test_unified_contribute_idempotency_key_is_scoped_per_user(client):
    register_user(client, email="unified-idem-owner@example.com", password="Password123")
    owner_tokens = login_user(client, email="unified-idem-owner@example.com", password="Password123")
    register_user(client, email="unified-idem-attacker@example.com", password="Password123")
    attacker_tokens = login_user(client, email="unified-idem-attacker@example.com", password="Password123")

    key = "shared-unified-idempotency-key"
    create_response = client.post(
        "/v1/contribute",
        headers={**auth_headers(owner_tokens["access_token"]), "Idempotency-Key": key},
        json={
            "kind": "text",
            "title": "Owner unified contribution",
            "body": "This unified response must not be replayed",
            "category": "transport",
        },
    )
    assert create_response.status_code == 201, create_response.text

    replay_response = client.post(
        "/v1/contribute",
        headers={**auth_headers(attacker_tokens["access_token"]), "Idempotency-Key": key},
        json={
            "kind": "text",
            "title": "Attacker unified replay attempt",
            "body": "Should not see owner unified data",
            "category": "transport",
        },
    )
    assert replay_response.status_code == 201, replay_response.text
    assert replay_response.json()["data"]["contribution"]["title"] == "Attacker unified replay attempt"
    assert "Owner unified contribution" not in replay_response.text
