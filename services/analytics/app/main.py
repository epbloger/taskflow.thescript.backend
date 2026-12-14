from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routers import admin, boards, companies, health, ktu, projects, system, users
from app.errors import install_error_handlers
from app.infrastructure.cache import RedisResponseCache
from app.infrastructure.db import engine
from app.infrastructure.redis_client import create_redis


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    redis = create_redis()
    app.state.redis = redis
    try:
        yield
    finally:
        await redis.aclose()  # type: ignore[attr-defined]
        await engine.dispose()


app = FastAPI(
    title="TASKFLOW Analytics API",
    version="1.2.0",
    docs_url="/api/analytics/docs",
    openapi_url="/api/analytics/openapi.json",
    redoc_url=None,
    lifespan=lifespan,
)
install_error_handlers(app)
app.add_middleware(RedisResponseCache, state=app.state)

for router in (
    health.router,
    users.router,
    projects.router,
    boards.router,
    companies.router,
    system.router,
    ktu.router,
    admin.router,
):
    app.include_router(router, prefix="/api/analytics")
