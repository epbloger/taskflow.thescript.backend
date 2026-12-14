import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from redis.exceptions import RedisError, ResponseError

from app.errors import AnalyticsError
from app.orchestration.event_processor import EVENT_CALCULATORS, EventProcessor
from app.worker import (
    ensure_consumer_group,
    invalidate_analytics_cache,
    pending_entries,
    process_entry,
    reconcile_action_log,
)


class FakeRedis:
    def __init__(self) -> None:
        self.acked: list[str] = []
        self.deleted: list[str] = []
        self.created = 0
        self.fail_group = False
        self.fail_xautoclaim = False

    async def xgroup_create(self, *args: Any, **kwargs: Any) -> None:
        self.created += 1
        if self.fail_group:
            self.fail_group = False
            raise RedisError("temporarily down")
        raise ResponseError("BUSYGROUP Consumer Group name already exists")

    async def xack(self, stream: str, group: str, message_id: str) -> int:
        self.acked.append(message_id)
        return 1

    async def scan_iter(self, *, match: str) -> AsyncIterator[str]:
        for key in ["analytics:cache:a", "elsewhere"]:
            if key.startswith(match.removesuffix("*")):
                yield key

    async def delete(self, *keys: str) -> int:
        self.deleted.extend(keys)
        return len(keys)

    async def xautoclaim(self, *args: Any, **kwargs: Any) -> list[Any]:
        if self.fail_xautoclaim:
            raise ResponseError("unknown command XAUTOCLAIM")
        return ["0-0", [("1-0", {"payload": "{}"})], []]


class FakeSessionContext:
    async def __aenter__(self) -> "FakeSessionContext":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None


class FakeSessionFactory:
    def __call__(self) -> FakeSessionContext:
        return FakeSessionContext()


class FakeProcessor:
    def __init__(self, *, failure: Exception | None = None):
        self.failure = failure
        self.payloads: list[dict[str, Any]] = []

    async def process(self, payload: dict[str, Any], session: Any) -> dict[str, Any]:
        self.payloads.append(payload)
        if self.failure:
            raise self.failure
        return {"processed": True}


class FakeRebuildService:
    def __init__(self) -> None:
        self.projects: list[int | None] = []
        self.calculators: list[frozenset[str] | None] = []
        self.reconciliations = 0

    async def rebuild(
        self,
        session: Any,
        project_id: int | None = None,
        redis: Any | None = None,
        calculators: frozenset[str] | None = None,
    ) -> dict[str, int]:
        if project_id is None and redis is not None:
            self.reconciliations += 1
        self.projects.append(project_id)
        self.calculators.append(calculators)
        return {"action_logs": 1}


@pytest.mark.asyncio
async def test_event_processor_accepts_supported_event_and_routes_project() -> None:
    service = FakeRebuildService()
    processor = EventProcessor(service)  # type: ignore[arg-type]
    result = await processor.process(
        json.dumps({"action_type": "task.moved", "project_id": 44}),
        FakeSessionContext(),  # type: ignore[arg-type]
    )
    assert result == {"processed": True, "action_type": "task.moved", "project_id": 44}
    assert service.projects == [44]
    assert service.calculators == [frozenset({"dwell_time", "task_load", "ktu", "summary"})]


@pytest.mark.asyncio
@pytest.mark.parametrize(("action_type", "calculators"), EVENT_CALCULATORS.items())
async def test_event_processor_routes_each_supported_action_to_calculators(
    action_type: str, calculators: frozenset[str]
) -> None:
    service = FakeRebuildService()
    processor = EventProcessor(service)  # type: ignore[arg-type]
    await processor.process(
        {"action_type": action_type, "project_id": 44},
        FakeSessionContext(),  # type: ignore[arg-type]
    )
    assert service.calculators == [calculators]


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", ["not-json", "[]", "{}", '{"action_type":"unknown"}'])
async def test_event_processor_rejects_malformed_and_unsupported_events(payload: str) -> None:
    processor = EventProcessor(FakeRebuildService())  # type: ignore[arg-type]
    with pytest.raises(AnalyticsError):
        await processor.process(payload, FakeSessionContext())  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_worker_group_creation_cache_invalidation_and_pending_fallback() -> None:
    redis = FakeRedis()
    await ensure_consumer_group(redis)
    assert redis.created == 1
    await invalidate_analytics_cache(redis)  # type: ignore[arg-type]
    assert redis.deleted == ["analytics:cache:a"]
    claimed = await pending_entries(redis, "worker-2")  # type: ignore[arg-type]
    assert claimed == [("1-0", {"payload": "{}"})]
    redis.fail_xautoclaim = True
    assert await pending_entries(redis, "worker-2") == []  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_worker_reconciles_mysql_action_log_after_redis_reconnect() -> None:
    service = FakeRebuildService()
    processor = EventProcessor(service)  # type: ignore[arg-type]
    await reconcile_action_log(
        FakeRedis(),  # type: ignore[arg-type]
        FakeSessionFactory(),  # type: ignore[arg-type]
        processor,
    )
    assert service.reconciliations == 1


@pytest.mark.asyncio
async def test_worker_acks_good_and_poison_messages_but_retries_processing_failures() -> None:
    redis = FakeRedis()
    processor = FakeProcessor()
    session_factory = FakeSessionFactory()

    ok = await process_entry(
        redis,
        session_factory,
        processor,
        "2-0",
        {"payload": '{"action_type":"task.created"}'},  # type: ignore[arg-type]
    )
    assert ok is True
    assert redis.acked == ["2-0"]
    assert processor.payloads == [{"action_type": "task.created"}]

    poison = await process_entry(
        redis,
        session_factory,
        processor,
        "3-0",
        {"payload": "broken"},  # type: ignore[arg-type]
    )
    assert poison is True
    assert redis.acked == ["2-0", "3-0"]

    failing = await process_entry(
        redis,
        session_factory,
        FakeProcessor(failure=RuntimeError("db down")),
        "4-0",
        {"payload": '{"action_type":"task.created"}'},  # type: ignore[arg-type]
    )
    assert failing is False
    assert "4-0" not in redis.acked


@pytest.mark.asyncio
async def test_worker_acks_non_object_payload() -> None:
    redis = FakeRedis()
    result = await process_entry(
        redis,
        FakeSessionFactory(),
        FakeProcessor(),
        "5-0",
        {"payload": "null"},  # type: ignore[arg-type]
    )
    assert result is True
    assert redis.acked == ["5-0"]
