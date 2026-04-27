import app.api.v1.routes.alerts as alerts_routes
import app.api.v1.routes.auth as auth_routes
import app.services.auth_identity_service as auth_identity_service
import app.services.supabase_auth_service as supabase_auth_service
import uuid
from app.core.exceptions import AppError
from app.core.responses import ErrorCode
from app.models.user import User
from sqlalchemy import select

from tests.utils import auth_headers, create_user_in_db


def _enable_supabase_mode(monkeypatch) -> None:
    monkeypatch.setattr(auth_routes.settings, "AUTH_PROVIDER", "supabase")
    monkeypatch.setattr(auth_routes.settings, "AUTH_LOCAL_ENABLED", False)
    monkeypatch.setattr(auth_identity_service.settings, "AUTH_PROVIDER", "supabase")
    monkeypatch.setattr(auth_identity_service.settings, "AUTH_LOCAL_ENABLED", False)


def test_auth_provider_mode_accepts_supabase(monkeypatch):
    monkeypatch.setattr(auth_identity_service.settings, "AUTH_PROVIDER", "supabase")
    assert auth_identity_service.auth_provider_mode() == "supabase"


def test_auth_supabase_register_login_refresh_me_flow(client, monkeypatch):
    _enable_supabase_mode(monkeypatch)
    email = "supabase-user@example.com"

    async def fake_sign_up_with_supabase(*, email: str | None, phone: str | None, password: str) -> dict:
        assert phone is None
        assert password == "Password123"
        return {
            "user": {
                "id": "supabase-user-id-123",
                "email": email,
                "phone": None,
                "email_confirmed_at": "2026-01-01T00:00:00Z",
                "user_metadata": {},
                "app_metadata": {},
            }
        }

    async def fake_sign_in_with_supabase(*, email: str | None, phone: str | None, password: str) -> dict:
        assert email == "supabase-user@example.com"
        assert phone is None
        assert password == "Password123"
        return {
            "access_token": "sb-access-token",
            "refresh_token": "sb-refresh-token",
            "token_type": "bearer",
            "expires_in": 3600,
        }

    async def fake_refresh_supabase_session(refresh_token: str) -> dict:
        assert refresh_token == "sb-refresh-token"
        return {
            "access_token": "sb-access-token-refreshed",
            "refresh_token": "sb-refresh-token-refreshed",
            "token_type": "bearer",
            "expires_in": 3600,
        }

    async def fake_sync_user_from_supabase_auth_payload(db, payload: dict) -> User:
        candidate_email = email
        payload_user = payload.get("user")
        if isinstance(payload_user, dict) and payload_user.get("email"):
            candidate_email = str(payload_user["email"])

        existing = (await db.execute(select(User).where(User.email == candidate_email))).scalar_one_or_none()
        if existing is not None:
            return existing

        user = User(
            email=candidate_email,
            phone=None,
            clerk_user_id="supabase-user-id-123",
            hashed_password="!supabase-managed!",
            consent_given=False,
            is_active=True,
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user

    async def fake_resolve_user_from_supabase_token(db, token: str) -> User:
        assert token in {"sb-access-token", "sb-access-token-refreshed", "any-supabase-token"}
        user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if user is None:
            user = User(
                email=email,
                phone=None,
                clerk_user_id="supabase-user-id-123",
                hashed_password="!supabase-managed!",
                consent_given=True,
                is_active=True,
            )
            db.add(user)
            await db.commit()
            await db.refresh(user)
        return user

    monkeypatch.setattr(auth_routes, "sign_up_with_supabase", fake_sign_up_with_supabase)
    monkeypatch.setattr(auth_routes, "sign_in_with_supabase", fake_sign_in_with_supabase)
    monkeypatch.setattr(auth_routes, "refresh_supabase_session", fake_refresh_supabase_session)
    monkeypatch.setattr(auth_routes, "sync_user_from_supabase_auth_payload", fake_sync_user_from_supabase_auth_payload)
    monkeypatch.setattr(supabase_auth_service, "resolve_user_from_supabase_token", fake_resolve_user_from_supabase_token)

    register_response = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "Password123", "consent": True},
    )
    assert register_response.status_code == 201, register_response.text
    assert register_response.json()["data"]["email"] == email

    login_response = client.post(
        "/v1/auth/login",
        json={"email": email, "password": "Password123"},
    )
    assert login_response.status_code == 200, login_response.text
    login_data = login_response.json()["data"]
    assert login_data["access_token"] == "sb-access-token"
    assert login_data["refresh_token"] == "sb-refresh-token"

    refresh_response = client.post(
        "/v1/auth/refresh",
        json={"refresh_token": "sb-refresh-token"},
    )
    assert refresh_response.status_code == 200, refresh_response.text
    refresh_data = refresh_response.json()["data"]
    assert refresh_data["access_token"] == "sb-access-token-refreshed"
    assert refresh_data["refresh_token"] == "sb-refresh-token-refreshed"

    me_response = client.get(
        "/v1/auth/me",
        headers=auth_headers("any-supabase-token"),
    )
    assert me_response.status_code == 200, me_response.text
    assert me_response.json()["data"]["email"] == email


def test_auth_supabase_login_bypasses_local_redis_lockout(client, monkeypatch):
    _enable_supabase_mode(monkeypatch)

    class ShouldNotBeCalledRedis:
        async def get(self, key: str):
            raise AssertionError(f"redis should not be called in supabase mode for key={key}")

    async def fake_sign_in_with_supabase(*, email: str | None, phone: str | None, password: str) -> dict:
        _ = (email, phone, password)
        return {
            "access_token": "sb-access-token",
            "refresh_token": "sb-refresh-token",
            "token_type": "bearer",
            "expires_in": 3600,
        }

    async def fake_sync_user_from_supabase_auth_payload(db, payload: dict) -> User:
        _ = payload
        user = (await db.execute(select(User).where(User.email == "supabase-redis@example.com"))).scalar_one_or_none()
        if user is None:
            user = User(
                email="supabase-redis@example.com",
                phone=None,
                clerk_user_id="supabase-user-id-redis",
                hashed_password="!supabase-managed!",
                consent_given=True,
                is_active=True,
            )
            db.add(user)
            await db.commit()
            await db.refresh(user)
        return user

    monkeypatch.setattr(auth_routes, "_redis_client", lambda: ShouldNotBeCalledRedis())
    monkeypatch.setattr(auth_routes, "sign_in_with_supabase", fake_sign_in_with_supabase)
    monkeypatch.setattr(auth_routes, "sync_user_from_supabase_auth_payload", fake_sync_user_from_supabase_auth_payload)

    login_response = client.post(
        "/v1/auth/login",
        json={"email": "supabase-redis@example.com", "password": "Password123"},
    )
    assert login_response.status_code == 200, login_response.text


def test_alerts_ws_accepts_provider_aware_supabase_token(client, monkeypatch):
    user_id = create_user_in_db(email="supabase-ws@example.com", password="Password123")

    async def fake_resolve_user_from_token(db, token: str) -> User:
        if token != "supabase-ws-token":
            raise AppError(ErrorCode.UNAUTHORIZED, "invalid token")
        user = await db.get(User, uuid.UUID(user_id))
        assert user is not None
        return user

    monkeypatch.setattr(alerts_routes, "resolve_user_from_token", fake_resolve_user_from_token)

    with client.websocket_connect("/v1/alerts/ws?token=supabase-ws-token") as ws:
        ws.close()
