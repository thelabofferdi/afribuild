from __future__ import annotations

import hashlib
import json
from contextlib import suppress
from typing import Any

from redis.asyncio import from_url
from redis.exceptions import RedisError

from app.core.config import settings


def normalize_request_payload(payload: dict[str, Any]) -> str:
    options = payload.get("options") or {}
    origin = payload.get("origin") or {}
    destination = payload.get("destination") or {}

    avoid_categories = sorted(
        {
            str(category).strip().lower()
            for category in options.get("avoid_categories", [])
            if str(category).strip()
        }
    )

    canonical = {
        "origin": {
            "lat": round(float(origin["lat"]), 5),
            "lng": round(float(origin["lng"]), 5),
        },
        "destination": {
            "lat": round(float(destination["lat"]), 5),
            "lng": round(float(destination["lng"]), 5),
        },
        "mode": str(payload.get("mode", "voiture")).lower(),
        "alternatives": int(options.get("alternatives", 3)),
        "avoid_categories": avoid_categories,
        "prefer_fastest": bool(options.get("prefer_fastest", True)),
    }
    return json.dumps(canonical, separators=(",", ":"), sort_keys=True)


def routing_cache_key(normalized_payload: str) -> str:
    digest = hashlib.sha256(normalized_payload.encode("utf-8")).hexdigest()
    return f"routing:compute:{digest}"


async def get_cached_response(cache_key: str) -> dict[str, Any] | None:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        cached = await client.get(cache_key)
    except RedisError:
        return None
    finally:
        with suppress(Exception):
            await client.aclose()

    if not cached:
        return None

    try:
        parsed = json.loads(cached)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict):
        return None
    parsed["cached"] = True
    return parsed


async def set_cached_response(cache_key: str, payload: dict[str, Any]) -> None:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        await client.set(
            cache_key,
            json.dumps(payload, separators=(",", ":"), sort_keys=True),
            ex=settings.ROUTING_CACHE_TTL_SECONDS,
        )
    except RedisError:
        return
    finally:
        with suppress(Exception):
            await client.aclose()
