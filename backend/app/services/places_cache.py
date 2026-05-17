from __future__ import annotations

import hashlib
import json
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from typing import Any
import uuid

from redis.asyncio import from_url
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.privacy import PlacesCacheV1


def cache_key(kind: str, payload: dict[str, Any]) -> str:
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    return f"places:{kind}:{digest}"


async def get_hot_cache(cache_key: str) -> dict[str, Any] | None:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        raw = await client.get(cache_key)
    except RedisError:
        return None
    finally:
        with suppress(Exception):
            await client.aclose()

    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


async def set_hot_cache(cache_key: str, payload: dict[str, Any]) -> None:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        await client.set(cache_key, json.dumps(payload, sort_keys=True, separators=(",", ":")), ex=180)
    except RedisError:
        return
    finally:
        with suppress(Exception):
            await client.aclose()


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


async def get_warm_cache(db: AsyncSession, cache_key: str) -> dict[str, Any] | None:
    row = await db.get(PlacesCacheV1, cache_key)
    if row is None:
        return None
    if _ensure_utc(row.expires_at) < datetime.now(timezone.utc):
        await db.delete(row)
        await db.commit()
        return None
    return row.payload if isinstance(row.payload, dict) else None


async def set_warm_cache(db: AsyncSession, cache_key: str, payload: dict[str, Any], ttl_seconds: int = 180) -> None:
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=max(30, int(ttl_seconds)))
    row = PlacesCacheV1(cache_key=cache_key, payload=payload, expires_at=expires_at)
    await db.merge(row)
    await db.commit()
