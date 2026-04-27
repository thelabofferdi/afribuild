from tests.utils import auth_headers, login_user, register_user


def test_gamification_profile_created_on_first_access(client):
    register_user(client, email="gamer@test.com", password="Password123")
    tokens = login_user(client, email="gamer@test.com", password="Password123")

    resp = client.get("/v1/gamification/profile", headers=auth_headers(tokens["access_token"]))
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["total_xp"] == 0
    assert data["level"] == 1
    assert data["level_name"] == "Explorateur"
    assert data["contributions_count"] == 0
    assert data["verifications_count"] == 0
    assert data["current_streak_days"] == 0
    assert isinstance(data["badges"], list)


def test_gamification_xp_history_empty_initially(client):
    register_user(client, email="xp@test.com", password="Password123")
    tokens = login_user(client, email="xp@test.com", password="Password123")

    resp = client.get("/v1/gamification/xp/history", headers=auth_headers(tokens["access_token"]))
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["items"] == []
    assert data["meta"]["count"] == 0


def test_gamification_leaderboard_returns_list(client):
    register_user(client, email="lead@test.com", password="Password123")
    tokens = login_user(client, email="lead@test.com", password="Password123")

    resp = client.get("/v1/gamification/leaderboard", headers=auth_headers(tokens["access_token"]))
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert "items" in data
    assert "period" in data
    assert data["period"] == "all_time"


def test_gamification_leaderboard_weekly(client):
    resp = client.get("/v1/gamification/leaderboard?period=weekly")
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["period"] == "weekly"


def test_gamification_missions_returns_list(client):
    resp = client.get("/v1/gamification/missions")
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert "items" in data
    assert isinstance(data["items"], list)


def test_gamification_profile_requires_auth(client):
    resp = client.get("/v1/gamification/profile")
    assert resp.status_code in (401, 403)


def test_gamification_xp_history_requires_auth(client):
    resp = client.get("/v1/gamification/xp/history")
    assert resp.status_code in (401, 403)
