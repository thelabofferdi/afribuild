from tests.utils import auth_headers, login_user, register_user


def test_saved_places_home_work_unique_and_crud(client):
    register_user(client, email="fav-user@example.com", password="Password123")
    tokens = login_user(client, email="fav-user@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    first = client.post(
        "/v1/me/places",
        headers=headers,
        json={
            "label": "Home",
            "place": {
                "place_id": "contrib:place-1",
                "name": "Home A",
                "lat": 6.37,
                "lng": 2.43,
                "address": "Route 1",
                "place_type": "home",
                "is_home": True,
            },
        },
    )
    assert first.status_code == 200, first.text
    first_payload = first.json()["data"]
    assert first_payload["is_home"] is True

    second = client.post(
        "/v1/me/places",
        headers=headers,
        json={
            "label": "Work",
            "place": {
                "place_id": "contrib:place-2",
                "name": "Work B",
                "lat": 6.38,
                "lng": 2.44,
                "address": "Route 2",
                "place_type": "work",
                "is_work": True,
            },
        },
    )
    assert second.status_code == 200, second.text
    second_payload = second.json()["data"]
    assert second_payload["is_work"] is True

    list_response = client.get("/v1/me/places", headers=headers)
    assert list_response.status_code == 200, list_response.text
    items = list_response.json()["data"]["items"]
    assert len(items) == 2

    updated = client.patch(
        f"/v1/me/places/{first_payload['id']}",
        headers=headers,
        json={"label": "Updated Home", "is_home": True},
    )
    assert updated.status_code == 200, updated.text
    updated_payload = updated.json()["data"]
    assert updated_payload["label"] == "Updated Home"

    mark_home = client.post(f"/v1/me/places/{second_payload['id']}/mark-home", headers=headers)
    assert mark_home.status_code == 200, mark_home.text
    assert mark_home.json()["data"]["is_home"] is True

    delete_response = client.delete(f"/v1/me/places/{first_payload['id']}", headers=headers)
    assert delete_response.status_code == 200, delete_response.text
    assert delete_response.json()["data"]["deleted_count"] == 1
