import asyncio
import time
from typing import Any

import httpx
import jwt
import pytest
from starlette.datastructures import State

from app.config import settings
from app.infrastructure.cache import RedisResponseCache
from app.infrastructure.php_client import PHPClient, PHPClientError


class CacheRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.fail_reads = False

    async def get(self, key: str) -> str | None:
        if self.fail_reads:
            raise OSError("redis down")
        return self.values.get(key)

    async def setex(self, key: str, ttl: int, value: str) -> None:
        self.values[key] = value


@pytest.mark.asyncio
async def test_response_cache_is_user_scoped_and_replays_200_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "analytics_cache_ttl", 30)
    redis = CacheRedis()
    state = State()
    state.redis = redis
    inner_calls = 0

    async def inner(scope: dict[str, Any], receive: Any, send: Any) -> None:
        nonlocal inner_calls
        inner_calls += 1
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send({"type": "http.response.body", "body": b'{"item":{"value":7}}'})

    jwt_token = jwt.encode(
        {"sub": "8", "exp": int(time.time()) + 600},
        "cache-test-secret-with-at-least-thirty-two-bytes",
        algorithm="HS256",
    )
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/analytics/users/8/summary",
        "query_string": b"period_start=2026-12-01",
        "headers": [(b"authorization", f"Bearer {jwt_token}".encode())],
    }
    middleware = RedisResponseCache(inner, state)  # type: ignore[arg-type]

    async def request_once() -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []

        async def receive() -> dict[str, Any]:
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message: dict[str, Any]) -> None:
            messages.append(message)

        await middleware(scope, receive, send)  # type: ignore[arg-type]
        return messages

    first = await request_once()
    second = await request_once()
    assert inner_calls == 1
    assert first[-1]["body"] == second[-1]["body"] == b'{"item":{"value":7}}'
    other_scope = {**scope, "headers": [(b"authorization", b"Bearer another-token")]}
    assert RedisResponseCache.cache_key(scope)[0] != RedisResponseCache.cache_key(other_scope)[0]


@pytest.mark.asyncio
async def test_response_cache_bypasses_missing_expired_tokens_and_unavailable_redis(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "jwt_algorithm", "HS256")
    monkeypatch.setattr(settings, "analytics_cache_ttl", 15)
    state = State()
    redis = CacheRedis()
    redis.fail_reads = True
    state.redis = redis
    calls = 0

    async def inner(scope: dict[str, Any], receive: Any, send: Any) -> None:
        nonlocal calls
        calls += 1
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    middleware = RedisResponseCache(inner, state)  # type: ignore[arg-type]

    async def invoke(headers: list[tuple[bytes, bytes]]) -> None:
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/api/analytics/users/8/actions",
            "query_string": b"",
            "headers": headers,
        }

        async def receive() -> dict[str, Any]:
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(_: dict[str, Any]) -> None:
            return None

        await middleware(scope, receive, send)  # type: ignore[arg-type]

    await invoke([])
    assert calls == 1
    await invoke([(b"authorization", b"Bearer cached-token")])
    assert calls == 2
    expired = jwt.encode(
        {"exp": int(time.time()) - 1},
        "cache-test-secret-with-at-least-thirty-two-bytes",
        algorithm="HS256",
    )
    _, ttl = RedisResponseCache.cache_key(
        {
            "headers": [(b"authorization", f"Bearer {expired}".encode())],
            "path": "/api/analytics/x",
            "query_string": b"",
        }
    )
    assert ttl == 0


class FakeResponse:
    def __init__(self, status_code: int, payload: Any):
        self.status_code = status_code
        self.payload = payload

    def json(self) -> Any:
        return self.payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                "bad status",
                request=httpx.Request("GET", "http://php.test"),
                response=httpx.Response(self.status_code),
            )


class FakeHttpClient:
    responses: list[Any] = []
    calls: list[tuple[str, dict[str, str]]] = []

    def __init__(self, *args: Any, **kwargs: Any):
        self.args = args
        self.kwargs = kwargs

    async def __aenter__(self) -> "FakeHttpClient":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    async def get(self, path: str, *, headers: dict[str, str]) -> FakeResponse:
        self.calls.append((path, headers))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


@pytest.mark.asyncio
async def test_php_client_unwraps_dtos_and_returns_none_on_not_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    FakeHttpClient.calls = []
    FakeHttpClient.responses = [FakeResponse(200, {"item": {"id": 5}}), FakeResponse(404, {})]
    monkeypatch.setattr(httpx, "AsyncClient", FakeHttpClient)
    client = PHPClient("http://php.test", timeout=2)
    assert await client.get("/project/5", "secret") == {"id": 5}
    assert await client.get("/project/999", "secret") is None
    assert FakeHttpClient.calls[0][1] == {"Authorization": "Bearer secret"}


@pytest.mark.asyncio
async def test_php_client_retries_server_errors_and_reports_final_transport_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleeps: list[float] = []

    async def fake_sleep(value: float) -> None:
        sleeps.append(value)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(httpx, "AsyncClient", FakeHttpClient)
    FakeHttpClient.responses = [FakeResponse(503, {}), FakeResponse(200, {"items": [{"id": 2}]})]
    assert await PHPClient("http://php.test", attempts=2).get("/project/1/member", "jwt") == [
        {"id": 2}
    ]
    assert sleeps == [0.1]

    request = httpx.Request("GET", "http://php.test/task/1")
    FakeHttpClient.responses = [httpx.ConnectError("offline", request=request)]
    with pytest.raises(PHPClientError, match="unavailable"):
        await PHPClient("http://php.test", attempts=1).get("/task/1", "jwt")
