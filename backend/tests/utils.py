import asyncio
import uuid
from datetime import datetime, timezone

import asyncpg
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.security import hash_password
from app.models.contribution import ContributionStatus
from app.models.user import UserRole


def register_user(client: TestClient, *, email: str, password: str) -> dict:
    response = client.post(
        "/v1/auth/register",
        json={"email": email, "password": password, "consent": True},
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


def login_user(client: TestClient, *, email: str, password: str) -> dict:
    response = client.post(
        "/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def create_user_in_db(*, email: str, password: str, role: UserRole = UserRole.user) -> str:
    async def _create() -> str:
        dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(dsn)
        user_id = uuid.uuid4()
        try:
            await conn.execute(
                """
                INSERT INTO users (
                    id,
                    email,
                    phone,
                    hashed_password,
                    role,
                    is_active,
                    consent_given,
                    trust_score,
                    created_at,
                    updated_at
                ) VALUES ($1, $2, NULL, $3, $4::userrole, TRUE, TRUE, 0.5, timezone('utc', now()), timezone('utc', now()))
                """,
                user_id,
                email,
                hash_password(password),
                role.value,
            )
        finally:
            await conn.close()
        return str(user_id)

    return asyncio.run(_create())


def create_published_contribution(
    *,
    author_id: str,
    title: str,
    published_at: datetime,
    category: str = "transport",
) -> str:
    async def _create() -> str:
        dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(dsn)
        contribution_id = uuid.uuid4()
        try:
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
                    policy_score,
                    spam_risk,
                    quality_score,
                    idempotency_key,
                    created_at,
                    updated_at,
                    published_at
                ) VALUES (
                    $1,
                    $2,
                    $3,
                    $4,
                    $5,
                    $6::contributionstatus,
                    NULL,
                    NULL,
                    $7::text[],
                    NULL,
                    NULL,
                    NULL,
                    NULL,
                    timezone('utc', now()),
                    timezone('utc', now()),
                    $8
                )
                """,
                contribution_id,
                uuid.UUID(author_id),
                title,
                f"Body for {title}",
                category,
                ContributionStatus.published.value,
                [],
                published_at.astimezone(timezone.utc),
            )
        finally:
            await conn.close()
        return str(contribution_id)

    return asyncio.run(_create())
