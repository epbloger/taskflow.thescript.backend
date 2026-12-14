from __future__ import annotations

from typing import Any

from redis.asyncio import Redis

from app.config import settings


def create_redis() -> Redis[Any]:
    return Redis.from_url(
        settings.redis_url, decode_responses=True, socket_connect_timeout=2, socket_timeout=5
    )
