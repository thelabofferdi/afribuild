from tests.utils import auth_headers, login_user, register_user


def test_unified_text_contribution_near_duplicate_sets_spam_risk(client):
    register_user(client, email="duplicate-author@example.com", password="Password123")
    tokens = login_user(client, email="duplicate-author@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    first = client.post(
        "/v1/contribute",
        headers=headers,
        json={
            "kind": "text",
            "title": "Route bloquee marche central",
            "body": "Route bloquee pres du marche central avec embouteillage important",
            "category": "incident",
            "lat": 6.37,
            "lng": 2.43,
        },
    )
    assert first.status_code == 201, first.text
    assert first.json()["data"]["contribution"]["spam_risk"] is None

    duplicate = client.post(
        "/v1/contribute",
        headers=headers,
        json={
            "kind": "text",
            "title": "Route bloquee marche central",
            "body": "Route bloquee pres du marche central avec embouteillage important",
            "category": "incident",
            "lat": 6.3702,
            "lng": 2.4302,
        },
    )
    assert duplicate.status_code == 201, duplicate.text
    assert duplicate.json()["data"]["contribution"]["spam_risk"] == 0.7


def test_unified_text_contribution_distant_match_is_not_duplicate(client):
    register_user(client, email="distant-author@example.com", password="Password123")
    tokens = login_user(client, email="distant-author@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    first = client.post(
        "/v1/contribute",
        headers=headers,
        json={
            "kind": "text",
            "title": "Route bloquee marche central",
            "body": "Route bloquee pres du marche central avec embouteillage important",
            "category": "incident",
            "lat": 6.37,
            "lng": 2.43,
        },
    )
    assert first.status_code == 201, first.text

    distant = client.post(
        "/v1/contribute",
        headers=headers,
        json={
            "kind": "text",
            "title": "Route bloquee marche central",
            "body": "Route bloquee pres du marche central avec embouteillage important",
            "category": "incident",
            "lat": 6.45,
            "lng": 2.5,
        },
    )
    assert distant.status_code == 201, distant.text
    assert distant.json()["data"]["contribution"]["spam_risk"] is None
