import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import asyncpg

from app.core.config import settings
from app.core.responses import ErrorCode
from app.models.contribution import ContributionStatus
from tests.utils import create_user_in_db


def _create_published_contribution_with_location(
    *,
    author_id: str,
    title: str,
    lat: float,
    lng: float,
    published_at: datetime,
    contribution_id: uuid.UUID | None = None,
) -> str:
    async def _create() -> str:
        dsn = settings.DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(dsn)
        row_id = contribution_id or uuid.uuid4()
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
                    $7,
                    $8,
                    $9::text[],
                    NULL,
                    NULL,
                    NULL,
                    NULL,
                    timezone('utc', now()),
                    timezone('utc', now()),
                    $10
                )
                """,
                row_id,
                uuid.UUID(author_id),
                title,
                f"Body for {title}",
                "transport",
                ContributionStatus.published.value,
                lat,
                lng,
                [],
                published_at.astimezone(timezone.utc),
            )
        finally:
            await conn.close()
        return str(row_id)

    return asyncio.run(_create())


def test_guest_can_fetch_viewport(client):
    author_id = create_user_in_db(email="viewport-guest-author@example.com", password="Password123")
    expected_id = _create_published_contribution_with_location(
        author_id=author_id,
        title="Viewport guest item",
        lat=6.370,
        lng=2.430,
        published_at=datetime.now(timezone.utc),
    )

    response = client.get(
        "/v1/feed/viewport",
        params={"min_lat": 6.3, "max_lat": 6.5, "min_lng": 2.3, "max_lng": 2.5},
    )

    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["meta"]["ranking_version"] == "v0_recency"
    assert any(item["id"] == expected_id for item in payload["items"])


def test_feed_viewport_filters_out_of_bounds_items(client):
    author_id = create_user_in_db(email="viewport-filter-author@example.com", password="Password123")
    in_bounds_id = _create_published_contribution_with_location(
        author_id=author_id,
        title="Inside viewport",
        lat=6.371,
        lng=2.431,
        published_at=datetime.now(timezone.utc),
    )
    out_of_bounds_id = _create_published_contribution_with_location(
        author_id=author_id,
        title="Outside viewport",
        lat=8.0,
        lng=2.431,
        published_at=datetime.now(timezone.utc),
    )

    response = client.get(
        "/v1/feed/viewport",
        params={"min_lat": 6.3, "max_lat": 6.5, "min_lng": 2.3, "max_lng": 2.5},
    )

    assert response.status_code == 200, response.text
    ids = {item["id"] for item in response.json()["data"]["items"]}
    assert in_bounds_id in ids
    assert out_of_bounds_id not in ids


def test_feed_viewport_cursor_pagination_is_stable(client):
    author_id_first = create_user_in_db(email="viewport-cursor-author-1@example.com", password="Password123")
    author_id_second = create_user_in_db(email="viewport-cursor-author-2@example.com", password="Password123")
    author_id_third = create_user_in_db(email="viewport-cursor-author-3@example.com", password="Password123")
    shared_ts = datetime.now(timezone.utc).replace(microsecond=0)
    older_ts = shared_ts - timedelta(minutes=1)

    first_id = str(uuid.UUID("00000000-0000-0000-0000-000000000003"))
    second_id = str(uuid.UUID("00000000-0000-0000-0000-000000000002"))
    third_id = str(uuid.UUID("00000000-0000-0000-0000-000000000001"))

    _create_published_contribution_with_location(
        author_id=author_id_first,
        title="Cursor item first",
        lat=6.371,
        lng=2.431,
        published_at=shared_ts,
        contribution_id=uuid.UUID(first_id),
    )
    _create_published_contribution_with_location(
        author_id=author_id_second,
        title="Cursor item second",
        lat=6.372,
        lng=2.432,
        published_at=shared_ts,
        contribution_id=uuid.UUID(second_id),
    )
    _create_published_contribution_with_location(
        author_id=author_id_third,
        title="Cursor item third",
        lat=6.373,
        lng=2.433,
        published_at=older_ts,
        contribution_id=uuid.UUID(third_id),
    )

    page_1 = client.get(
        "/v1/feed/viewport",
        params={"min_lat": 6.3, "max_lat": 6.5, "min_lng": 2.3, "max_lng": 2.5, "limit": 2},
    )
    assert page_1.status_code == 200, page_1.text
    payload_1 = page_1.json()["data"]

    page_1_ids = [item["id"] for item in payload_1["items"]]
    assert page_1_ids == [first_id, second_id]
    assert payload_1["meta"]["next_cursor"]

    page_2 = client.get(
        "/v1/feed/viewport",
        params={
            "min_lat": 6.3,
            "max_lat": 6.5,
            "min_lng": 2.3,
            "max_lng": 2.5,
            "limit": 2,
            "cursor": payload_1["meta"]["next_cursor"],
        },
    )
    assert page_2.status_code == 200, page_2.text
    payload_2 = page_2.json()["data"]

    page_2_ids = [item["id"] for item in payload_2["items"]]
    assert page_2_ids == [third_id]
    assert payload_2["meta"]["next_cursor"] is None
    assert set(page_1_ids).isdisjoint(page_2_ids)


def test_feed_viewport_invalid_bounds_returns_validation_error(client):
    response = client.get(
        "/v1/feed/viewport",
        params={"min_lat": 6.6, "max_lat": 6.5, "min_lng": 2.3, "max_lng": 2.5},
    )

    assert response.status_code == 422, response.text
    payload = response.json()
    assert payload["error"]["code"] == ErrorCode.VALIDATION_ERROR
