import asyncio
from contextlib import suppress

from redis.asyncio import from_url
from sqlalchemy import text

from app.core.config import settings
from app.db.session import engine


async def get_health_status() -> dict:
    db_up = await _with_timeout(_check_db())
    redis_up = await _with_timeout(_check_redis())

    if db_up and redis_up:
        status = "ok"
    elif db_up:
        status = "degraded"
    else:
        status = "down"

    return {
        "status": status,
        "checks": {
            "database": "up" if db_up else "down",
            "redis": "up" if redis_up else "down",
        },
    }


async def _check_db() -> bool:
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


async def _check_redis() -> bool:
    client = from_url(settings.REDIS_URL, decode_responses=True)
    try:
        pong = await client.ping()
        return bool(pong)
    except Exception:
        return False
    finally:
        with suppress(Exception):
            await client.aclose()


async def _with_timeout(check_coro) -> bool:
    try:
        return await asyncio.wait_for(check_coro, timeout=settings.HEALTHCHECK_TIMEOUT_SECONDS)
    except Exception:
        return False
