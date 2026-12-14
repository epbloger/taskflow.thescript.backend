import base64
import hashlib
import json
import logging
import time
from typing import Any

import jwt
from redis.exceptions import RedisError
from starlette.datastructures import State
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import settings

logger = logging.getLogger("analytics.cache")


class RedisResponseCache:
    def __init__(self, app: ASGIApp, state: State):
        self.app = app
        self.state = state

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not self.should_cache(scope):
            await self.app(scope, receive, send)
            return

        redis = getattr(self.state, "redis", None)
        if redis is None:
            await self.app(scope, receive, send)
            return

        key, ttl = self.cache_key(scope)
        if ttl <= 0:
            await self.app(scope, receive, send)
            return

        try:
            cached = await redis.get(key)
        except (RedisError, OSError, TimeoutError):
            logger.warning("Redis cache read failed; using MySQL", exc_info=True)
            cached = None
        if cached:
            try:
                value = json.loads(cached)
                body = base64.b64decode(value["body"])
                headers = [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ]
                await send({"type": "http.response.start", "status": 200, "headers": headers})
                await send({"type": "http.response.body", "body": body})
                return
            except (ValueError, KeyError, TypeError):
                logger.warning("Ignoring malformed analytics cache entry %s", key)

        response_body = bytearray()
        status_code = 0

        async def cache_send(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
            elif message["type"] == "http.response.body":
                response_body.extend(message.get("body", b""))
            await send(message)

        await self.app(scope, receive, cache_send)
        if status_code != 200 or len(response_body) > 1_000_000:
            return
        try:
            value = json.dumps({"body": base64.b64encode(response_body).decode("ascii")})
            await redis.setex(key, ttl, value)
        except (RedisError, OSError, TimeoutError):
            logger.warning(
                "Redis cache write failed; response was served from MySQL", exc_info=True
            )

    @staticmethod
    def should_cache(scope: Scope) -> bool:
        if scope.get("type") != "http" or scope.get("method") != "GET":
            return False
        path = str(scope.get("path", ""))
        if not path.startswith("/api/analytics/") or path.endswith("/health"):
            return False
        headers = dict(scope.get("headers", []))
        return bool(headers.get(b"authorization"))

    @staticmethod
    def cache_key(scope: Scope) -> tuple[str, int]:
        headers = dict(scope.get("headers", []))
        token = headers.get(b"authorization", b"")
        identity = hashlib.sha256(token).hexdigest()
        path = str(scope.get("path", ""))
        query = bytes(scope.get("query_string", b"")).decode("latin-1")
        request_hash = hashlib.sha256(f"{path}?{query}:{identity}".encode()).hexdigest()
        ttl = max(0, settings.analytics_cache_ttl)
        try:
            raw_token = token.decode("latin-1").split(" ", maxsplit=1)[-1]
            claims: dict[str, Any] = jwt.decode(
                raw_token,
                options={"verify_signature": False, "verify_exp": False},
                algorithms=[settings.jwt_algorithm],
            )
            expires_at = claims.get("exp")
            if isinstance(expires_at, (int, float)):
                ttl = min(ttl, int(expires_at - time.time()))
        except (jwt.PyJWTError, UnicodeDecodeError):
            pass
        return f"analytics:cache:{request_hash}", max(0, ttl)
