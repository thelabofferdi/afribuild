import app.api.v1.routes.auth as auth_routes
from redis.exceptions import RedisError

from tests.utils import auth_headers, login_user, register_user


def test_auth_register_login_refresh_me_flow(client):
    register_user(client, email="user@example.com", password="Password123")

    tokens = login_user(client, email="user@example.com", password="Password123")
    assert tokens["access_token"]
    assert tokens["refresh_token"]

    refresh_response = client.post(
        "/v1/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )
    assert refresh_response.status_code == 200, refresh_response.text
    refreshed = refresh_response.json()["data"]
    assert refreshed["access_token"]
    assert refreshed["refresh_token"]

    me_response = client.get("/v1/auth/me", headers=auth_headers(tokens["access_token"]))
    assert me_response.status_code == 200, me_response.text
    me_data = me_response.json()["data"]
    assert me_data["email"] == "user@example.com"
    assert me_data["role"] == "user"


def test_auth_login_bruteforce_lockout_with_redis_ttl(client):
    register_user(client, email="lock@example.com", password="Password123")

    for _ in range(4):
        response = client.post(
            "/v1/auth/login",
            json={"email": "lock@example.com", "password": "bad-password"},
        )
        assert response.status_code == 401, response.text
        assert response.json()["error"]["code"] == "UNAUTHORIZED"

    blocked = client.post(
        "/v1/auth/login",
        json={"email": "lock@example.com", "password": "bad-password"},
    )
    assert blocked.status_code == 429, blocked.text
    assert blocked.json()["error"]["code"] == "RATE_LIMITED"


def test_auth_login_success_resets_failed_attempts(client):
    register_user(client, email="reset@example.com", password="Password123")

    for _ in range(2):
        response = client.post(
            "/v1/auth/login",
            json={"email": "reset@example.com", "password": "wrong-pass"},
        )
        assert response.status_code == 401, response.text

    ok = client.post(
        "/v1/auth/login",
        json={"email": "reset@example.com", "password": "Password123"},
    )
    assert ok.status_code == 200, ok.text

    after_reset = client.post(
        "/v1/auth/login",
        json={"email": "reset@example.com", "password": "wrong-pass"},
    )
    assert after_reset.status_code == 401, after_reset.text
    assert after_reset.json()["error"]["code"] == "UNAUTHORIZED"


def test_auth_login_fail_closed_when_redis_unavailable(client, monkeypatch):
    register_user(client, email="failclosed@example.com", password="Password123")

    class FailingRedis:
        async def get(self, key: str):
            raise RedisError("redis unavailable")

        async def aclose(self):
            return None

    monkeypatch.setattr(auth_routes, "_redis_client", lambda: FailingRedis())

    response = client.post(
        "/v1/auth/login",
        json={"email": "failclosed@example.com", "password": "Password123"},
    )
    assert response.status_code == 429, response.text
    body = response.json()
    assert body["error"]["code"] == "RATE_LIMITED"
    assert body["error"]["message"] == auth_routes.settings.AUTH_REDIS_FAIL_MESSAGE


def test_auth_login_fail_closed_when_failed_attempts_reset_errors(client, monkeypatch):
    register_user(client, email="failclosed-reset@example.com", password="Password123")

    class FailingDeleteRedis:
        async def get(self, key: str):
            return "0"

        async def delete(self, key: str):
            raise RedisError("redis unavailable on delete")

        async def aclose(self):
            return None

    monkeypatch.setattr(auth_routes, "_redis_client", lambda: FailingDeleteRedis())

    response = client.post(
        "/v1/auth/login",
        json={"email": "failclosed-reset@example.com", "password": "Password123"},
    )
    assert response.status_code == 429, response.text
    body = response.json()
    assert body["error"]["code"] == "RATE_LIMITED"
    assert body["error"]["message"] == auth_routes.settings.AUTH_REDIS_FAIL_MESSAGE


def test_auth_capabilities_contract(client):
    response = client.get("/v1/auth/capabilities")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["provider"] in {"local", "supabase"}
    assert data["password_login_enabled"] is True
    assert data["registration_enabled"] is True
    assert data["identifiers"] == ["email", "phone"]
    assert data["email_confirmation"]["resend_endpoint"] == "/v1/auth/confirm-email/resend"
    assert data["password_reset"]["request_endpoint"] == "/v1/auth/password-reset/request"
    assert data["token"]["token_type"] == "bearer"
    assert data["token"]["access_expires_in"] > 0
