"""Tests for notifications, dashboard, smart search, favorite routes."""
from __future__ import annotations

import asyncio
import json
import uuid

import asyncpg

from app.core.config import settings
from app.models.user import UserRole
from tests.utils import auth_headers, create_user_in_db, login_user, register_user

from app.services.smart_search_service import _time_slot


def _seed_abuse_observability_rows(*, actor_id: str) -> str:
    async def _seed() -> str:
        dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(dsn)
        contribution_id = uuid.uuid4()
        try:
            await conn.execute(
                """
                INSERT INTO audit_logs (
                    id,
                    actor_id,
                    action,
                    resource_type,
                    resource_id,
                    payload,
                    created_at
                ) VALUES (
                    $1,
                    $2,
                    'contribution.cooldown.rate_limited',
                    'user',
                    $3,
                    $4::jsonb,
                    timezone('utc', now())
                )
                """,
                uuid.uuid4(),
                uuid.UUID(actor_id),
                actor_id,
                json.dumps({"trust_score": 0.2, "suspicious_count": 3}),
            )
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
                    'Suspicious dashboard item',
                    'Needs review',
                    'incident',
                    'human_review'::contributionstatus,
                    6.37,
                    2.43,
                    $3::text[],
                    0.8,
                    timezone('utc', now()),
                    timezone('utc', now())
                )
                """,
                contribution_id,
                uuid.UUID(actor_id),
                [],
            )
        finally:
            await conn.close()
        return str(contribution_id)

    return asyncio.run(_seed())


# ── Smart Search ─────────────────────────────────────────────────────

class TestSmartSearch:
    def test_time_slot_morning(self):
        assert _time_slot(7) == "morning"

    def test_time_slot_lunch(self):
        assert _time_slot(12) == "lunch"

    def test_time_slot_night(self):
        assert _time_slot(2) == "night"

    def test_trending_returns_200(self, client):
        resp = client.get("/v1/search/trending")
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert "items" in data
        assert "meta" in data

    def test_trending_with_location(self, client):
        resp = client.get(
            "/v1/search/trending",
            params={"lat": 6.35, "lng": 2.41, "since_hours": 168},
        )
        assert resp.status_code == 200, resp.text

    def test_suggestions_returns_200(self, client):
        resp = client.get("/v1/search/suggestions")
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert "time_slot" in data
        assert "suggestions" in data

    def test_suggestions_with_hour(self, client):
        resp = client.get("/v1/search/suggestions", params={"hour": 12})
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["time_slot"] == "lunch"

    def test_popular_nearby_returns_200(self, client):
        resp = client.get(
            "/v1/search/popular-nearby",
            params={"lat": 6.35, "lng": 2.41},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert "items" in data

    def test_popular_nearby_requires_lat_lng(self, client):
        resp = client.get("/v1/search/popular-nearby")
        assert resp.status_code == 422


# ── Notifications ────────────────────────────────────────────────────

class TestNotifications:
    def test_list_requires_auth(self, client):
        resp = client.get("/v1/notifications")
        assert resp.status_code == 401

    def test_list_authenticated(self, client):
        register_user(client, email="notif1@test.com", password="Password123")
        tokens = login_user(client, email="notif1@test.com", password="Password123")
        headers = auth_headers(tokens["access_token"])
        resp = client.get("/v1/notifications", headers=headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert "items" in data
        assert data["meta"]["total"] == 0

    def test_unread_count(self, client):
        register_user(client, email="notif2@test.com", password="Password123")
        tokens = login_user(client, email="notif2@test.com", password="Password123")
        headers = auth_headers(tokens["access_token"])
        resp = client.get("/v1/notifications/unread-count", headers=headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["total"] == 0

    def test_mark_read_empty(self, client):
        register_user(client, email="notif3@test.com", password="Password123")
        tokens = login_user(client, email="notif3@test.com", password="Password123")
        headers = auth_headers(tokens["access_token"])
        resp = client.post(
            "/v1/notifications/mark-read",
            json={"mark_all": True},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["data"]["marked"] == 0

    def test_preferences_list(self, client):
        register_user(client, email="notif4@test.com", password="Password123")
        tokens = login_user(client, email="notif4@test.com", password="Password123")
        headers = auth_headers(tokens["access_token"])
        resp = client.get("/v1/notifications/preferences", headers=headers)
        assert resp.status_code == 200, resp.text
        prefs = resp.json()["data"]
        assert isinstance(prefs, list)
        assert len(prefs) > 0

    def test_update_preference(self, client):
        register_user(client, email="notif5@test.com", password="Password123")
        tokens = login_user(client, email="notif5@test.com", password="Password123")
        headers = auth_headers(tokens["access_token"])
        resp = client.put(
            "/v1/notifications/preferences",
            json={"category": "gamification", "enabled": False},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["category"] == "gamification"
        assert data["enabled"] is False


# ── Dashboard ────────────────────────────────────────────────────────

class TestDashboard:
    def test_requires_auth(self, client):
        resp = client.get("/v1/dashboard")
        assert resp.status_code == 401

    def test_dashboard_returns_200(self, client):
        register_user(client, email="dash1@test.com", password="Password123")
        tokens = login_user(client, email="dash1@test.com", password="Password123")
        headers = auth_headers(tokens["access_token"])
        resp = client.get("/v1/dashboard", headers=headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert "contributions" in data
        assert "xp" in data
        assert "leaderboard_rank" in data
        assert "recent_badges" in data
        assert "activity" in data
        assert "unread_notifications" in data

    def test_dashboard_default_values(self, client):
        register_user(client, email="dash2@test.com", password="Password123")
        tokens = login_user(client, email="dash2@test.com", password="Password123")
        headers = auth_headers(tokens["access_token"])
        resp = client.get("/v1/dashboard", headers=headers)
        data = resp.json()["data"]
        assert data["contributions"]["total"] == 0
        assert data["xp"]["total_xp"] == 0
        assert data["xp"]["level"] == 1

    def test_abuse_overview_requires_auth(self, client):
        resp = client.get("/v1/dashboard/abuse")
        assert resp.status_code == 401

    def test_abuse_overview_requires_moderator_or_admin(self, client):
        register_user(client, email="dash-abuse-user@test.com", password="Password123")
        tokens = login_user(client, email="dash-abuse-user@test.com", password="Password123")

        resp = client.get("/v1/dashboard/abuse", headers=auth_headers(tokens["access_token"]))
        assert resp.status_code == 403

    def test_abuse_overview_returns_audit_and_suspect_contributions(self, client):
        actor_id = create_user_in_db(email="dash-abuse-actor@test.com", password="Password123")
        contribution_id = _seed_abuse_observability_rows(actor_id=actor_id)
        create_user_in_db(email="dash-abuse-moderator@test.com", password="Password123", role=UserRole.moderator)
        moderator_tokens = login_user(client, email="dash-abuse-moderator@test.com", password="Password123")

        resp = client.get("/v1/dashboard/abuse", headers=auth_headers(moderator_tokens["access_token"]))
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]

        assert data["abuse_events"]
        assert data["abuse_events"][0]["action"] == "contribution.cooldown.rate_limited"
        assert data["abuse_events"][0]["payload"]["suspicious_count"] == 3

        suspect_ids = {item["id"] for item in data["suspect_contributions"]}
        assert contribution_id in suspect_ids
        suspect = next(item for item in data["suspect_contributions"] if item["id"] == contribution_id)
        assert "human_review" in suspect["reasons"]
        assert "high_spam_risk" in suspect["reasons"]
        assert suspect["lat"] == 6.37
        assert suspect["lng"] == 2.43

        categories = {item["category"]: item["count"] for item in data["aggregates"]["by_category"]}
        assert categories["incident"] == 1

        zones = {item["zone_key"]: item for item in data["aggregates"]["by_zone"]}
        assert "6.37:2.43" in zones
        assert zones["6.37:2.43"]["count"] == 1
        assert zones["6.37:2.43"]["max_spam_risk"] == 0.8


# ── Favorite Routes ──────────────────────────────────────────────────

class TestFavoriteRoutes:
    def test_create_requires_auth(self, client):
        resp = client.post("/v1/routes/favorites", json={
            "name": "Test",
            "origin_lat": 6.35,
            "origin_lng": 2.41,
            "dest_lat": 6.37,
            "dest_lng": 2.43,
        })
        assert resp.status_code == 401

    def test_create_and_list(self, client):
        register_user(client, email="fav1@test.com", password="Password123")
        tokens = login_user(client, email="fav1@test.com", password="Password123")
        headers = auth_headers(tokens["access_token"])

        resp = client.post(
            "/v1/routes/favorites",
            json={
                "name": "Maison → Travail",
                "origin_lat": 6.35,
                "origin_lng": 2.41,
                "dest_lat": 6.37,
                "dest_lng": 2.43,
                "mode": "voiture",
                "origin_label": "Maison",
                "dest_label": "Bureau",
            },
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["name"] == "Maison → Travail"
        route_id = data["id"]

        resp = client.get("/v1/routes/favorites", headers=headers)
        assert resp.status_code == 200, resp.text
        items = resp.json()["data"]["items"]
        assert len(items) == 1
        assert items[0]["id"] == route_id

    def test_use_favorite(self, client):
        register_user(client, email="fav2@test.com", password="Password123")
        tokens = login_user(client, email="fav2@test.com", password="Password123")
        headers = auth_headers(tokens["access_token"])

        resp = client.post(
            "/v1/routes/favorites",
            json={
                "name": "Test Route",
                "origin_lat": 6.35,
                "origin_lng": 2.41,
                "dest_lat": 6.37,
                "dest_lng": 2.43,
            },
            headers=headers,
        )
        route_id = resp.json()["data"]["id"]

        resp = client.post(f"/v1/routes/favorites/{route_id}/use", headers=headers)
        assert resp.status_code == 200, resp.text
        assert resp.json()["data"]["usage_count"] == 1

    def test_delete_favorite(self, client):
        register_user(client, email="fav3@test.com", password="Password123")
        tokens = login_user(client, email="fav3@test.com", password="Password123")
        headers = auth_headers(tokens["access_token"])

        resp = client.post(
            "/v1/routes/favorites",
            json={
                "name": "Temp Route",
                "origin_lat": 6.35,
                "origin_lng": 2.41,
                "dest_lat": 6.37,
                "dest_lng": 2.43,
            },
            headers=headers,
        )
        route_id = resp.json()["data"]["id"]

        resp = client.delete(f"/v1/routes/favorites/{route_id}", headers=headers)
        assert resp.status_code == 200, resp.text
        assert resp.json()["data"]["deleted"] is True

    def test_list_recurring_empty(self, client):
        register_user(client, email="fav4@test.com", password="Password123")
        tokens = login_user(client, email="fav4@test.com", password="Password123")
        headers = auth_headers(tokens["access_token"])

        resp = client.get("/v1/routes/recurring", headers=headers)
        assert resp.status_code == 200, resp.text
        assert resp.json()["data"]["items"] == []

    def test_delete_nonexistent_returns_404(self, client):
        register_user(client, email="fav5@test.com", password="Password123")
        tokens = login_user(client, email="fav5@test.com", password="Password123")
        headers = auth_headers(tokens["access_token"])

        fake_id = str(uuid.uuid4())
        resp = client.delete(f"/v1/routes/favorites/{fake_id}", headers=headers)
        assert resp.status_code == 404
