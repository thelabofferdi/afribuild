from app.core.responses import ErrorCode
from app.models.user import UserRole
from tests.utils import auth_headers, create_user_in_db, login_user, register_user


def _set_privacy_modes(client, token: str, *, private_enabled: bool, public_enabled: bool) -> None:
    response = client.post(
        "/v1/privacy/modes",
        headers=auth_headers(token),
        json={
            "private_tracking_enabled": private_enabled,
            "public_contribution_enabled": public_enabled,
            "consent_version": "v2.0",
            "source": "privacy_center",
        },
    )
    assert response.status_code == 200, response.text


def test_create_public_zone_requires_public_contribution_mode(client):
    register_user(client, email="zones-no-public@example.com", password="Password123")
    tokens = login_user(client, email="zones-no-public@example.com", password="Password123")
    access_token = tokens["access_token"]

    _set_privacy_modes(client, access_token, private_enabled=True, public_enabled=False)

    response = client.post(
        "/v1/map/zones",
        headers=auth_headers(access_token),
        json={
            "title": "Carrefour Vedoko",
            "description": "Zone de trafic dense",
            "lat": 6.3715,
            "lng": 2.4218,
            "radius_m": 180,
            "category": "traffic",
            "tags": ["embouteillage", "carrefour"],
        },
    )
    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == ErrorCode.FORBIDDEN


def test_public_zone_label_publish_flow_and_guest_read(client):
    register_user(client, email="zones-contributor@example.com", password="Password123")
    tokens = login_user(client, email="zones-contributor@example.com", password="Password123")
    access_token = tokens["access_token"]

    _set_privacy_modes(client, access_token, private_enabled=True, public_enabled=True)

    created = client.post(
        "/v1/map/zones",
        headers=auth_headers(access_token),
        json={
            "title": "  Zone Etoile Rouge  ",
            "description": "  Point de repere utile  ",
            "lat": 6.3699,
            "lng": 2.4151,
            "radius_m": 220,
            "category": "landmark",
            "tags": ["Landmark", "landmark", "repere"],
        },
    )
    assert created.status_code == 201, created.text
    created_payload = created.json()["data"]
    label_id = created_payload["id"]
    assert created_payload["status"] == "pending"
    assert created_payload["slug"] == "zone-etoile-rouge"
    assert created_payload["tags"] == ["landmark", "repere"]

    mine_before = client.get("/v1/map/zones/mine", headers=auth_headers(access_token))
    assert mine_before.status_code == 200, mine_before.text
    mine_items = mine_before.json()["data"]["items"]
    assert any(item["id"] == label_id and item["status"] == "pending" for item in mine_items)

    moderator_email = "zones-moderator@example.com"
    create_user_in_db(email=moderator_email, password="Password123", role=UserRole.moderator)
    moderator_tokens = login_user(client, email=moderator_email, password="Password123")

    moderated = client.post(
        f"/v1/map/zones/{label_id}/moderate",
        headers=auth_headers(moderator_tokens["access_token"]),
        json={
            "decision": "publish",
            "reason_code": "community_verified",
            "notes": "Validated by moderation",
            "confidence": 0.92,
        },
    )
    assert moderated.status_code == 200, moderated.text
    moderated_payload = moderated.json()["data"]
    assert moderated_payload["status"] == "published"
    assert moderated_payload["confidence"] == 0.92

    public = client.get(
        "/v1/map/zones/public",
        params={
            "min_lat": 6.30,
            "max_lat": 6.50,
            "min_lng": 2.30,
            "max_lng": 2.50,
            "category": "landmark",
            "limit": 100,
        },
    )
    assert public.status_code == 200, public.text
    public_items = public.json()["data"]["items"]
    assert any(item["id"] == label_id for item in public_items)

    published = next(item for item in public_items if item["id"] == label_id)
    assert published["status"] == "published"
    assert "created_by_user_id" not in published


def test_public_zone_label_reject_stays_hidden_from_public(client):
    register_user(client, email="zones-reject-contributor@example.com", password="Password123")
    tokens = login_user(client, email="zones-reject-contributor@example.com", password="Password123")
    access_token = tokens["access_token"]

    _set_privacy_modes(client, access_token, private_enabled=True, public_enabled=True)

    created = client.post(
        "/v1/map/zones",
        headers=auth_headers(access_token),
        json={
            "title": "Zone Test Reject",
            "lat": 6.366,
            "lng": 2.422,
            "radius_m": 150,
            "category": "zone",
            "tags": ["test"],
        },
    )
    assert created.status_code == 201, created.text
    label_id = created.json()["data"]["id"]

    moderator_email = "zones-reject-moderator@example.com"
    create_user_in_db(email=moderator_email, password="Password123", role=UserRole.moderator)
    moderator_tokens = login_user(client, email=moderator_email, password="Password123")

    rejected = client.post(
        f"/v1/map/zones/{label_id}/moderate",
        headers=auth_headers(moderator_tokens["access_token"]),
        json={
            "decision": "reject",
            "reason_code": "insufficient_evidence",
            "notes": "Too vague",
        },
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["data"]["status"] == "rejected"

    public = client.get(
        "/v1/map/zones/public",
        params={
            "min_lat": 6.30,
            "max_lat": 6.50,
            "min_lng": 2.30,
            "max_lng": 2.50,
            "limit": 100,
        },
    )
    assert public.status_code == 200, public.text
    public_items = public.json()["data"]["items"]
    assert all(item["id"] != label_id for item in public_items)
