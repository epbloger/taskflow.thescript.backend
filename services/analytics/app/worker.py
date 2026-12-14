from __future__ import annotations

import asyncio
import json
import logging
import signal
from collections.abc import Callable
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError, ResponseError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import settings
from app.errors import AnalyticsError
from app.infrastructure.db import SessionFactory
from app.infrastructure.redis_client import create_redis
from app.orchestration.event_processor import EventProcessor

logger = logging.getLogger("analytics.worker")


async def ensure_consumer_group(redis: Redis[Any]) -> None:
    try:
        await redis.xgroup_create(
            settings.analytics_redis_stream, settings.analytics_redis_group, id="0", mkstream=True
        )
    except ResponseError as error:
        if "BUSYGROUP" not in str(error):
            raise


async def process_entry(
    redis: Redis[Any],
    session_factory: async_sessionmaker[Any],
    processor: EventProcessor,
    message_id: str,
    fields: dict[str, Any],
) -> bool:
    raw_payload = fields.get("payload")
    if not isinstance(raw_payload, str):
        logger.error("Skipping Redis event %s without a payload", message_id)
        await acknowledge(redis, message_id)
        return True
    try:
        parsed = json.loads(raw_payload)
        if not isinstance(parsed, dict):
            raise ValueError("Event payload must be an object")
    except (json.JSONDecodeError, ValueError):
        logger.exception("Skipping malformed analytics event %s", message_id)
        await acknowledge(redis, message_id)
        return True

    try:
        async with session_factory() as session:
            await processor.process(parsed, session)
        await invalidate_analytics_cache(redis)
        await acknowledge(redis, message_id)
        return True
    except AnalyticsError as error:
        if 400 <= error.status_code < 500:
            logger.error("Discarding invalid analytics event %s: %s", message_id, error.message)
            await acknowledge(redis, message_id)
            return True
        logger.exception("Analytics event %s failed; leaving it pending for retry", message_id)
        return False
    except Exception:
        logger.exception("Analytics event %s failed; leaving it pending for retry", message_id)
        return False


async def acknowledge(redis: Redis[Any], message_id: str) -> None:
    await redis.xack(  # type: ignore[no-untyped-call]
        settings.analytics_redis_stream, settings.analytics_redis_group, message_id
    )


async def invalidate_analytics_cache(redis: Redis[Any]) -> None:
    keys = [key async for key in redis.scan_iter(match="analytics:cache:*")]
    if keys:
        await redis.delete(*keys)


async def reconcile_action_log(
    redis: Redis[Any],
    session_factory: async_sessionmaker[Any],
    processor: EventProcessor,
) -> None:
    """Rebuild derived data after startup or Redis recovery.

    PHP commits each event to MySQL before publishing it to Redis. A publish
    skipped during a Redis outage therefore still exists in the action log;
    rebuilding here makes those events visible even though no stream message
    was created for them.
    """
    async with session_factory() as session:
        await processor.rebuild_service.rebuild(session, redis=redis)


async def pending_entries(redis: Redis[Any], consumer: str) -> list[tuple[str, dict[str, Any]]]:
    try:
        response = await redis.xautoclaim(
            settings.analytics_redis_stream,
            settings.analytics_redis_group,
            consumer,
            min_idle_time=30000,
            start_id="0-0",
            count=10,
        )
    except ResponseError as error:
        if "unknown command" in str(error).lower():
            return []
        raise
    if len(response) < 2:
        return []
    return [(message_id, fields) for message_id, fields in response[1]]


async def run_worker(
    stop_event: asyncio.Event | None = None,
    *,
    redis: Redis[Any] | None = None,
    session_factory: async_sessionmaker[Any] = SessionFactory,
    processor: EventProcessor | None = None,
    sleep: Callable[[float], Any] = asyncio.sleep,
) -> None:
    should_stop = stop_event or asyncio.Event()
    redis_client = redis or create_redis()
    event_processor = processor or EventProcessor(redis=redis_client)
    consumer = settings.analytics_redis_consumer
    backoff_seconds = 1.0
    group_ready = False
    try:
        while not should_stop.is_set():
            try:
                if not group_ready:
                    await ensure_consumer_group(redis_client)
                    await reconcile_action_log(redis_client, session_factory, event_processor)
                    group_ready = True
                pending = await pending_entries(redis_client, consumer)
                if pending:
                    for message_id, fields in pending:
                        await process_entry(
                            redis_client, session_factory, event_processor, message_id, fields
                        )
                    backoff_seconds = 1.0
                    continue

                messages = await redis_client.xreadgroup(
                    settings.analytics_redis_group,
                    consumer,
                    {settings.analytics_redis_stream: ">"},
                    count=10,
                    block=2000,
                )
                for _, entries in messages:
                    for message_id, fields in entries:
                        await process_entry(
                            redis_client, session_factory, event_processor, message_id, fields
                        )
                backoff_seconds = 1.0
            except RedisError:
                group_ready = False
                logger.exception("Redis is unavailable; retrying in %.1f seconds", backoff_seconds)
                try:
                    await asyncio.wait_for(should_stop.wait(), timeout=backoff_seconds)
                except TimeoutError:
                    pass
                backoff_seconds = min(backoff_seconds * 2, 30.0)
            except Exception:
                logger.exception("Worker iteration failed")
                try:
                    await asyncio.wait_for(should_stop.wait(), timeout=backoff_seconds)
                except TimeoutError:
                    pass
                backoff_seconds = min(backoff_seconds * 2, 30.0)
    finally:
        if redis is None:
            await redis_client.aclose()  # type: ignore[attr-defined]


async def main() -> None:
    logging.basicConfig(level=settings.log_level.upper())
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signum, stop_event.set)
    await run_worker(stop_event)


if __name__ == "__main__":
    asyncio.run(main())
