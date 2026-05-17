from __future__ import annotations

import hashlib
import json
from contextlib import suppress
from typing import Any

from redis.asyncio import from_url
from redis.exceptions import RedisError

from app.core.config import settings
from app.core.observability import incr_map_heat_cache_event


def cache_key(
    *,
    min_lat: float,
    max_lat: float,
    min_lng: float,
    max_lng: float,
    since_hours: int,
    window_minutes: int,
    mode: str | None,
    limit: int,
) -> str:
    payload = {
        "min_lat": round(min_lat, 5),
        "max_lat": round(max_lat, 5),
        "min_lng": round(min_lng, 5),
        "max_lng": round(max_lng, 5),
        "since_hours": int(since_hours),
        "window_minutes": int(window_minutes),
        "mode": str(mode or "*"),
        "limit": int(limit),
    }
    digest = hashlib.sha256(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).hexdigest()
    return f"map:heat:traffic:{digest}"


async def get_cached(cache_key_value: str) -> dict[str, Any] | None:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        raw = await client.get(cache_key_value)
    except RedisError:
        incr_map_heat_cache_event(outcome="redis_error")
        return None
    finally:
        with suppress(Exception):
            await client.aclose()

    if not raw:
        incr_map_heat_cache_event(outcome="miss")
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        incr_map_heat_cache_event(outcome="decode_error")
        return None
    if not isinstance(payload, dict):
        incr_map_heat_cache_event(outcome="decode_error")
        return None

    meta = payload.get("meta") if isinstance(payload.get("meta"), dict) else {}
    payload["meta"] = {
        **meta,
        "cached": True,
    }
    incr_map_heat_cache_event(outcome="hit")
    return payload


async def set_cached(cache_key_value: str, payload: dict[str, Any]) -> None:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        await client.set(
            cache_key_value,
            json.dumps(payload, separators=(",", ":"), sort_keys=True),
            ex=max(30, int(settings.MAP_HEAT_CACHE_TTL_SECONDS)),
        )
        incr_map_heat_cache_event(outcome="store_ok")
    except RedisError:
        incr_map_heat_cache_event(outcome="store_error")
        return
    finally:
        with suppress(Exception):
            await client.aclose()
