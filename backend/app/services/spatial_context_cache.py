from __future__ import annotations

import json
from contextlib import suppress
from typing import Any

from redis.asyncio import from_url
from redis.exceptions import RedisError

from app.core.config import settings


def route_context_cache_key(route_hash: str) -> str:
    return f"spatial_context:route:{route_hash}"


def cues_cache_key(context_id: str, version: str = "v1") -> str:
    return f"spatial_context:cues:{context_id}:{version}"


def live_cache_key(session_id: str) -> str:
    return f"spatial_context:live:{session_id}"


async def get_cache_payload(cache_key: str) -> dict[str, Any] | None:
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


async def set_cache_payload(cache_key: str, payload: dict[str, Any], ttl_seconds: int | None = None) -> None:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    ttl = max(30, int(ttl_seconds or settings.SPATIAL_CONTEXT_CACHE_TTL_SECONDS))
    try:
        await client.set(cache_key, json.dumps(payload, sort_keys=True, separators=(",", ":")), ex=ttl)
    except RedisError:
        return
    finally:
        with suppress(Exception):
            await client.aclose()
