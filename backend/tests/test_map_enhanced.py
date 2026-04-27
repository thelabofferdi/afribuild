"""Tests for enhanced map features: clustering, zone intelligence, annotations, heatmap."""
import asyncio
import uuid

import asyncpg

from tests.utils import auth_headers, create_user_in_db, login_user, register_user

from app.core.config import settings
from app.models.contribution import ContributionStatus
from app.services.clustering_service import _cell_size_for_zoom


# ── Helpers ───────────────────────────────────────────────────────────

def _create_published_contribution(
    author_id: str,
    lat: float = 6.35,
    lng: float = 2.41,
    category: str = "pothole",
    title: str = "Test contribution",
) -> str:
    async def _create() -> str:
        dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(dsn)
        try:
            cid = uuid.uuid4()
            await conn.execute(
                """
                INSERT INTO contributions
                    (id, author_id, title, body, category, status, lat, lng, media_refs, created_at, updated_at, published_at)
                VALUES
                    ($1, $2, $3, $4, $5, $6, $7, $8, $9, NOW(), NOW(), NOW())
                """,
                cid,
                uuid.UUID(author_id),
                title,
                "Test body content",
                category,
                ContributionStatus.published.value,
                lat,
                lng,
                [],
            )
            return str(cid)
        finally:
            await conn.close()

    return asyncio.run(_create())


# ── Smart Clustering ─────────────────────────────────────────────────

class TestSmartClustering:
    def test_cell_size_for_zoom(self):
        assert _cell_size_for_zoom(1) == 40.0
        assert _cell_size_for_zoom(12) == 0.02
        assert _cell_size_for_zoom(18) == 0.0003

    def test_cluster_endpoint_returns_200(self, client):
        resp = client.get(
            "/v1/map/clusters",
            params={
                "min_lat": 6.30,
                "max_lat": 6.40,
                "min_lng": 2.35,
                "max_lng": 2.45,
                "zoom": 12,
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["meta"]["zoom"] == 12
        assert "items" in data

    def test_cluster_with_contributions(self, client):
        author_id = create_user_in_db(email="cluster_author@test.com", password="Password123")
        _create_published_contribution(author_id, lat=6.35, lng=2.41, category="pothole")
        _create_published_contribution(author_id, lat=6.351, lng=2.411, category="pothole")
        _create_published_contribution(author_id, lat=6.352, lng=2.412, category="flood")

        resp = client.get(
            "/v1/map/clusters",
            params={
                "min_lat": 6.30,
                "max_lat": 6.40,
                "min_lng": 2.35,
                "max_lng": 2.45,
                "zoom": 12,
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["meta"]["total_points"] == 3
        assert data["meta"]["clustered"] is True

    def test_cluster_returns_points_at_high_zoom(self, client):
        author_id = create_user_in_db(email="cluster_zoom@test.com", password="Password123")
        _create_published_contribution(author_id, lat=6.35, lng=2.41)

        resp = client.get(
            "/v1/map/clusters",
            params={
                "min_lat": 6.30,
                "max_lat": 6.40,
                "min_lng": 2.35,
                "max_lng": 2.45,
                "zoom": 16,
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["meta"]["clustered"] is False
        assert data["type"] == "points"

    def test_cluster_invalid_bbox(self, client):
        resp = client.get(
            "/v1/map/clusters",
            params={
                "min_lat": 6.40,
                "max_lat": 6.30,
                "min_lng": 2.35,
                "max_lng": 2.45,
                "zoom": 12,
            },
        )
        assert resp.status_code == 422 or resp.status_code == 400


# ── Zone Intelligence ────────────────────────────────────────────────

class TestZoneIntelligence:
    def test_zone_stats_empty(self, client):
        resp = client.get(
            "/v1/map/zone-stats",
            params={
                "min_lat": 6.30,
                "max_lat": 6.40,
                "min_lng": 2.35,
                "max_lng": 2.45,
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["stats"]["total_contributions"] == 0
        assert "safety_score" in data
        assert data["safety_level"] in ("good", "moderate", "caution", "danger")

    def test_zone_stats_with_data(self, client):
        author_id = create_user_in_db(email="zone_author@test.com", password="Password123")
        _create_published_contribution(author_id, lat=6.35, lng=2.41, category="pothole")
        _create_published_contribution(author_id, lat=6.36, lng=2.42, category="accident")

        resp = client.get(
            "/v1/map/zone-stats",
            params={
                "min_lat": 6.30,
                "max_lat": 6.40,
                "min_lng": 2.35,
                "max_lng": 2.45,
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["stats"]["recent_contributions"] == 2
        assert "categories" in data
        assert "top_contributors" in data
        assert "trend" in data


# ── Collaborative Annotations ───────────────────────────────────────

class TestAnnotations:
    def test_create_annotation_requires_auth(self, client):
        resp = client.post(
            "/v1/map/annotations",
            json={
                "annotation_type": "road_quality",
                "lat": 6.35,
                "lng": 2.41,
                "rating": 3,
                "comment": "Route dégradée",
            },
        )
        assert resp.status_code in (401, 403)

    def test_create_annotation_success(self, client):
        register_user(client, email="annotator@test.com", password="Password123")
        tokens = login_user(client, email="annotator@test.com", password="Password123")

        resp = client.post(
            "/v1/map/annotations",
            json={
                "annotation_type": "road_quality",
                "lat": 6.35,
                "lng": 2.41,
                "rating": 2,
                "comment": "Route très dégradée, nids de poule multiples",
            },
            headers=auth_headers(tokens["access_token"]),
        )
        assert resp.status_code == 201, resp.text
        data = resp.json()["data"]
        assert data["annotation_type"] == "road_quality"
        assert data["rating"] == 2
        assert "xp" in data

    def test_create_annotation_invalid_type(self, client):
        register_user(client, email="annotator2@test.com", password="Password123")
        tokens = login_user(client, email="annotator2@test.com", password="Password123")

        resp = client.post(
            "/v1/map/annotations",
            json={
                "annotation_type": "invalid_type",
                "lat": 6.35,
                "lng": 2.41,
                "rating": 3,
            },
            headers=auth_headers(tokens["access_token"]),
        )
        assert resp.status_code == 400 or resp.status_code == 422

    def test_list_annotations_viewport(self, client):
        create_user_in_db(email="annotator3@test.com", password="Password123")
        register_user(client, email="annotator4@test.com", password="Password123")
        tokens = login_user(client, email="annotator4@test.com", password="Password123")

        # Create annotation via API
        client.post(
            "/v1/map/annotations",
            json={
                "annotation_type": "lighting",
                "lat": 6.35,
                "lng": 2.41,
                "rating": 1,
                "comment": "Aucun éclairage",
            },
            headers=auth_headers(tokens["access_token"]),
        )

        resp = client.get(
            "/v1/map/annotations",
            params={
                "min_lat": 6.30,
                "max_lat": 6.40,
                "min_lng": 2.35,
                "max_lng": 2.45,
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["meta"]["count"] >= 1
        assert data["items"][0]["annotation_type"] == "lighting"

    def test_agree_annotation(self, client):
        register_user(client, email="ann_author@test.com", password="Password123")
        author_tokens = login_user(client, email="ann_author@test.com", password="Password123")

        # Create annotation
        create_resp = client.post(
            "/v1/map/annotations",
            json={
                "annotation_type": "safety",
                "lat": 6.35,
                "lng": 2.41,
                "rating": 1,
            },
            headers=auth_headers(author_tokens["access_token"]),
        )
        annotation_id = create_resp.json()["data"]["id"]

        # Second user agrees
        register_user(client, email="ann_voter@test.com", password="Password123")
        voter_tokens = login_user(client, email="ann_voter@test.com", password="Password123")

        resp = client.post(
            f"/v1/map/annotations/{annotation_id}/agree",
            json={"agrees": True},
            headers=auth_headers(voter_tokens["access_token"]),
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["your_vote"] == "agree"
        assert data["agree_count"] == 1

    def test_self_agree_forbidden(self, client):
        register_user(client, email="self_ann@test.com", password="Password123")
        tokens = login_user(client, email="self_ann@test.com", password="Password123")

        create_resp = client.post(
            "/v1/map/annotations",
            json={
                "annotation_type": "flood_risk",
                "lat": 6.35,
                "lng": 2.41,
                "rating": 5,
            },
            headers=auth_headers(tokens["access_token"]),
        )
        annotation_id = create_resp.json()["data"]["id"]

        resp = client.post(
            f"/v1/map/annotations/{annotation_id}/agree",
            json={"agrees": True},
            headers=auth_headers(tokens["access_token"]),
        )
        assert resp.status_code == 403


# ── Contribution Heatmap ─────────────────────────────────────────────

class TestContributionHeatmap:
    def test_heatmap_empty(self, client):
        resp = client.get(
            "/v1/map/heatmap/contributions",
            params={
                "min_lat": 6.30,
                "max_lat": 6.40,
                "min_lng": 2.35,
                "max_lng": 2.45,
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["meta"]["total_points"] == 0
        assert data["cells"] == []

    def test_heatmap_with_data(self, client):
        author_id = create_user_in_db(email="heatmap_author@test.com", password="Password123")
        _create_published_contribution(author_id, lat=6.35, lng=2.41, category="pothole")
        _create_published_contribution(author_id, lat=6.351, lng=2.411, category="pothole")
        _create_published_contribution(author_id, lat=6.38, lng=2.43, category="flood")

        resp = client.get(
            "/v1/map/heatmap/contributions",
            params={
                "min_lat": 6.30,
                "max_lat": 6.40,
                "min_lng": 2.35,
                "max_lng": 2.45,
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["meta"]["total_points"] == 3
        assert len(data["cells"]) >= 1
        assert data["cells"][0]["intensity"] > 0

    def test_heatmap_category_filter(self, client):
        author_id = create_user_in_db(email="heatmap_cat@test.com", password="Password123")
        _create_published_contribution(author_id, lat=6.35, lng=2.41, category="pothole")
        _create_published_contribution(author_id, lat=6.36, lng=2.42, category="flood")

        resp = client.get(
            "/v1/map/heatmap/contributions",
            params={
                "min_lat": 6.30,
                "max_lat": 6.40,
                "min_lng": 2.35,
                "max_lng": 2.45,
                "category": "pothole",
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["meta"]["total_points"] == 1
        assert data["meta"]["category_filter"] == "pothole"

    def test_category_summary(self, client):
        author_id = create_user_in_db(email="catsum@test.com", password="Password123")
        _create_published_contribution(author_id, lat=6.35, lng=2.41, category="pothole")
        _create_published_contribution(author_id, lat=6.36, lng=2.42, category="pothole")
        _create_published_contribution(author_id, lat=6.37, lng=2.43, category="flood")

        resp = client.get(
            "/v1/map/heatmap/categories",
            params={
                "min_lat": 6.30,
                "max_lat": 6.40,
                "min_lng": 2.35,
                "max_lng": 2.45,
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["total"] == 3
        assert len(data["categories"]) == 2
        # pothole should be first (2 > 1)
        assert data["categories"][0]["category"] == "pothole"
        assert data["categories"][0]["count"] == 2
