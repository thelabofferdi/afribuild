from __future__ import annotations

import hashlib
import json
from contextlib import suppress
from typing import Any

from redis.asyncio import from_url
from redis.exceptions import RedisError

from app.core.config import settings


def cache_key(*, min_lat: float, max_lat: float, min_lng: float, max_lng: float, since_hours: int, mode: str, limit: int) -> str:
    payload = {
        "min_lat": round(float(min_lat), 5),
        "max_lat": round(float(max_lat), 5),
        "min_lng": round(float(min_lng), 5),
        "max_lng": round(float(max_lng), 5),
        "since_hours": int(since_hours),
        "mode": str(mode),
        "limit": int(limit),
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    return f"risk:zones:{digest}"


async def get_cached(cache_key_value: str) -> dict[str, Any] | None:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        raw = await client.get(cache_key_value)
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
    if not isinstance(payload, dict):
        return None

    meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
    payload["meta"] = {
        **meta,
        "cached": True,
    }
    return payload


async def set_cached(cache_key_value: str, payload: dict[str, Any]) -> None:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        await client.set(
            cache_key_value,
            json.dumps(payload, sort_keys=True, separators=(",", ":")),
            ex=int(max(30, settings.RISK_ZONE_CACHE_TTL_SECONDS)),
        )
    except RedisError:
        return
    finally:
        with suppress(Exception):
            await client.aclose()
