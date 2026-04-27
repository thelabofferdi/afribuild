import asyncio
import json
import uuid
from urllib.parse import urlparse

import asyncpg

from app.core.config import settings
from app.core.responses import ErrorCode
from tests.utils import auth_headers, login_user, register_user


def _seed_osm_place(*, osm_id: int, name: str, layer: str, lat: float, lng: float) -> None:
    async def _seed() -> None:
        dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(dsn)
        try:
            await conn.execute(
                """
                INSERT INTO osm_features (
                    id,
                    osm_id,
                    osm_type,
                    layer,
                    name,
                    tags,
                    geom,
                    source_attribution,
                    imported_at
                ) VALUES (
                    $1,
                    $2,
                    $3,
                    $4,
                    $5,
                    $6::jsonb,
                    ST_SetSRID(ST_MakePoint($7, $8), 4326),
                    $9,
                    timezone('utc', now())
                )
                ON CONFLICT (osm_id) DO UPDATE SET
                    name = EXCLUDED.name,
                    layer = EXCLUDED.layer,
                    tags = EXCLUDED.tags,
                    geom = EXCLUDED.geom
                """,
                uuid.uuid4(),
                osm_id,
                "node",
                layer,
                name,
                json.dumps({"name": name}),
                lng,
                lat,
                "© OpenStreetMap contributors (ODbL)",
            )
        finally:
            await conn.close()

    asyncio.run(_seed())


def test_places_search_reverse_nearby_and_details(client):
    register_user(client, email="places-user@example.com", password="Password123")
    tokens = login_user(client, email="places-user@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    _seed_osm_place(osm_id=101, name="Pharmacy Central", layer="poi", lat=6.37, lng=2.43)
    _seed_osm_place(osm_id=102, name="Central Market", layer="poi", lat=6.371, lng=2.431)

    search = client.get(
        "/v1/places/search",
        headers=headers,
        params={"q": "Central", "lat": 6.37, "lng": 2.43, "limit": 5},
    )
    assert search.status_code == 200, search.text
    search_payload = search.json()["data"]
    assert search_payload["items"]
    assert search_payload["meta"]["count"] >= 1

    history = client.get("/v1/me/search-history", headers=headers)
    assert history.status_code == 200, history.text
    history_payload = history.json()["data"]
    assert history_payload["items"]
    assert history_payload["items"][0]["query"] == "Central"

    reverse = client.get(
        "/v1/places/reverse",
        headers=headers,
        params={"lat": 6.37, "lng": 2.43},
    )
    assert reverse.status_code == 200, reverse.text
    reverse_payload = reverse.json()["data"]
    assert reverse_payload["place"] is not None

    nearby = client.get(
        "/v1/places/nearby",
        headers=headers,
        params={"lat": 6.37, "lng": 2.43, "radius_m": 1200, "categories": ["poi"]},
    )
    assert nearby.status_code == 200, nearby.text
    nearby_payload = nearby.json()["data"]
    assert nearby_payload["items"]

    place_id = nearby_payload["items"][0]["place_id"]
    details = client.get(f"/v1/places/{place_id}", headers=headers)
    assert details.status_code == 200, details.text
    details_payload = details.json()["data"]
    assert details_payload["place_id"] == place_id


def test_places_search_requires_validation_for_bbox(client):
    response = client.get("/v1/places/search", params={"q": "Central", "bbox": "2.5,6.5,2.4,6.4"})
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] in {ErrorCode.VALIDATION_ERROR, ErrorCode.UNAUTHORIZED}


def test_place_reference_images_fallback_prompts_contribution(client, monkeypatch):
    _seed_osm_place(osm_id=201, name="Hotel Cotonou", layer="poi", lat=6.37, lng=2.43)

    async def fake_collect_online_reference_images(*, place_name, tags, limit):
        _ = (place_name, tags, limit)
        return []

    monkeypatch.setattr("app.services.places_service._collect_online_reference_images", fake_collect_online_reference_images)

    response = client.get("/v1/places/osm:201/reference-images", params={"limit": 5})
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["meta"]["count"] == 0
    assert payload["meta"]["needs_more_images"] is True
    assert payload["contribution_prompt"] is not None
    assert payload["contribution_prompt"]["requires_auth"] is True
    assert payload["contribution_prompt"]["upload_endpoint"] == "/v1/media/presigned-url"


def test_place_reference_images_no_prompt_when_enough_results(client, monkeypatch):
    register_user(client, email="images-user@example.com", password="Password123")
    tokens = login_user(client, email="images-user@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    _seed_osm_place(osm_id=202, name="Business Center", layer="poi", lat=6.371, lng=2.431)

    async def fake_collect_online_reference_images(*, place_name, tags, limit):
        _ = (place_name, tags, limit)
        return [
            {
                "image_url": "https://example.org/a.jpg",
                "thumbnail_url": "https://example.org/a-thumb.jpg",
                "source": "test",
                "title": "A",
                "author": "author",
                "license": "cc-by",
                "attribution_url": "https://example.org/a",
            },
            {
                "image_url": "https://example.org/b.jpg",
                "thumbnail_url": "https://example.org/b-thumb.jpg",
                "source": "test",
                "title": "B",
                "author": "author",
                "license": "cc-by",
                "attribution_url": "https://example.org/b",
            },
            {
                "image_url": "https://example.org/c.jpg",
                "thumbnail_url": "https://example.org/c-thumb.jpg",
                "source": "test",
                "title": "C",
                "author": "author",
                "license": "cc-by",
                "attribution_url": "https://example.org/c",
            },
        ]

    monkeypatch.setattr("app.services.places_service._collect_online_reference_images", fake_collect_online_reference_images)

    response = client.get("/v1/places/osm:202/reference-images", headers=headers, params={"limit": 5})
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["meta"]["count"] == 3
    assert payload["meta"]["needs_more_images"] is False
    assert payload["contribution_prompt"] is None


def test_place_reference_images_rewrites_wikimedia_urls_to_backend_proxy(client, monkeypatch):
    _seed_osm_place(osm_id=204, name="Proxy Place", layer="poi", lat=6.373, lng=2.433)

    original_image = "https://upload.wikimedia.org/wikipedia/commons/a/a9/Test.jpg"
    original_thumb = "https://commons.wikimedia.org/wiki/Special:FilePath/Test.jpg?width=900"

    async def fake_collect_online_reference_images(*, place_name, tags, limit):
        _ = (place_name, tags, limit)
        return [
            {
                "image_url": original_image,
                "thumbnail_url": original_thumb,
                "source": "wikimedia_commons",
                "title": "Test",
                "author": "Wikimedia contributors",
                "license": "cc-by-sa",
                "attribution_url": "https://commons.wikimedia.org/wiki/File:Test.jpg",
            }
        ]

    monkeypatch.setattr("app.services.places_service._collect_online_reference_images", fake_collect_online_reference_images)

    response = client.get("/v1/places/osm:204/reference-images", params={"limit": 5})
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["images"]

    item = payload["images"][0]
    assert item["source_image_url"] == original_image
    assert item["source_thumbnail_url"] == original_thumb
    assert item["image_url"].startswith("http://testserver/v1/places/reference-images/proxy?")
    assert item["thumbnail_url"].startswith("http://testserver/v1/places/reference-images/proxy?")


def test_place_reference_images_proxy_endpoint_returns_image_content(client, monkeypatch):
    _seed_osm_place(osm_id=205, name="Proxy Content Place", layer="poi", lat=6.374, lng=2.434)

    async def fake_collect_online_reference_images(*, place_name, tags, limit):
        _ = (place_name, tags, limit)
        return [
            {
                "image_url": "https://upload.wikimedia.org/wikipedia/commons/a/a9/Test.jpg",
                "thumbnail_url": None,
                "source": "wikimedia_commons",
                "title": "Test",
                "author": "Wikimedia contributors",
                "license": "cc-by-sa",
                "attribution_url": "https://commons.wikimedia.org/wiki/File:Test.jpg",
            }
        ]

    async def fake_download_reference_image(_remote_url: str):
        return (b"fake-image-bytes", "image/jpeg")

    monkeypatch.setattr("app.services.places_service._collect_online_reference_images", fake_collect_online_reference_images)
    monkeypatch.setattr("app.services.places_service._download_reference_image", fake_download_reference_image)

    images_response = client.get("/v1/places/osm:205/reference-images", params={"limit": 5})
    assert images_response.status_code == 200, images_response.text
    image_url = images_response.json()["data"]["images"][0]["image_url"]

    parsed = urlparse(image_url)
    proxied = client.get(f"{parsed.path}?{parsed.query}")
    assert proxied.status_code == 200, proxied.text
    assert proxied.headers["content-type"].startswith("image/jpeg")
    assert proxied.content == b"fake-image-bytes"


def test_place_reference_images_proxy_endpoint_rejects_invalid_signature(client):
    response = client.get(
        "/v1/places/reference-images/proxy",
        params={
            "u": "aW52YWxpZA",
            "sig": "invalid-signature",
        },
    )
    assert response.status_code == 422 or response.status_code == 404


def test_place_contribution_mission_accept_and_complete(client):
    register_user(client, email="mission-user@example.com", password="Password123")
    tokens = login_user(client, email="mission-user@example.com", password="Password123")
    headers = auth_headers(tokens["access_token"])

    _seed_osm_place(osm_id=203, name="Mission Place", layer="poi", lat=6.372, lng=2.432)

    accept = client.post(
        "/v1/places/osm:203/contribution-mission/accept",
        headers=headers,
        json={"required_images": 1},
    )
    assert accept.status_code == 200, accept.text
    accept_payload = accept.json()["data"]
    assert accept_payload["status"] == "accepted"
    assert accept_payload["required_images"] == 1

    complete = client.post(
        "/v1/places/osm:203/contribution-mission/complete",
        headers=headers,
        json={
            "media_refs": ["contributions/mission-photo-1.jpg"],
            "note": "Photo de reference sur place",
            "category_hint": "infrastructure",
        },
    )
    assert complete.status_code == 200, complete.text
    complete_payload = complete.json()["data"]
    assert complete_payload["status"] == "completed"
    assert complete_payload["contribution_id"] is not None
