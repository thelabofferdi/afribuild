from tests.utils import auth_headers, login_user, register_user


def test_search_history_listing_and_purge(client):
    register_user(client, email="history-user@example.com", password="Password123")
    tokens = login_user(client, email="history-user@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    client.get("/v1/places/search", headers=headers, params={"q": "market", "lat": 6.37, "lng": 2.43})
    client.get("/v1/places/search", headers=headers, params={"q": "school", "lat": 6.38, "lng": 2.44})

    history = client.get("/v1/me/search-history", headers=headers)
    assert history.status_code == 200, history.text
    payload = history.json()["data"]
    assert payload["meta"]["count"] >= 2

    purge = client.delete("/v1/me/search-history", headers=headers)
    assert purge.status_code == 200, purge.text
    assert purge.json()["data"]["deleted_count"] >= 2

    empty = client.get("/v1/me/search-history", headers=headers)
    assert empty.status_code == 200, empty.text
    assert empty.json()["data"]["items"] == []
