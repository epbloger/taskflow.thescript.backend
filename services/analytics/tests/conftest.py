from collections.abc import AsyncIterator
from datetime import date, datetime, timedelta
from typing import Any

import httpx
import jwt
import pytest
import pytest_asyncio
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    insert,
    text,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api import dependencies
from app.infrastructure.models import (
    ActionLog,
    AnalyticsSummary,
    Base,
    KtuRecord,
    TaskDwellTime,
    UserTaskLoad,
)
from app.main import app


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.calls: list[tuple[Any, ...]] = []

    async def get(self, key: str) -> str | None:
        self.calls.append(("get", key))
        return self.values.get(key)

    async def setex(self, key: str, ttl: int, value: str) -> None:
        self.calls.append(("setex", key, ttl))
        self.values[key] = value

    async def ping(self) -> bool:
        return True

    async def scan_iter(self, *, match: str) -> AsyncIterator[str]:
        for key in list(self.values):
            if key.startswith(match.removesuffix("*")):
                yield key

    async def delete(self, *keys: str) -> int:
        self.calls.append(("delete", *keys))
        for key in keys:
            self.values.pop(key, None)
        return len(keys)


def core_schema() -> MetaData:
    metadata = MetaData()
    Table(
        "users",
        metadata,
        Column("id", BigInteger, primary_key=True),
        Column("username", String(80)),
    )
    Table(
        "project",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("name", String(100)),
        Column("type", String(40)),
        Column("owner_id", BigInteger),
    )
    Table(
        "board",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("project_id", Integer),
        Column("name", String(100)),
    )
    Table(
        "board_columns",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("board_id", Integer),
        Column("label", String(100)),
        Column("name", String(100)),
        Column("is_final", Boolean),
        Column("sort_order", Integer),
    )
    Table(
        "company",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("name", String(100)),
        Column("status", String(40)),
    )
    Table(
        "project_user",
        metadata,
        Column("project_id", Integer),
        Column("user_id", BigInteger),
        Column("role", String(40)),
        Column("joined_at", DateTime),
        Column("is_left", Boolean, nullable=False, default=False, server_default=text("0")),
        Column("left_at", DateTime),
    )
    Table(
        "company_member",
        metadata,
        Column("company_id", Integer),
        Column("user_id", BigInteger),
        Column("role", String(40)),
        Column("joined_at", DateTime),
    )
    Table("roles", metadata, Column("id", Integer, primary_key=True), Column("name", String(40)))
    Table("user_roles", metadata, Column("user_id", BigInteger), Column("role_id", Integer))
    Table(
        "tasks",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("board_id", Integer),
        Column("column_id", Integer),
        Column("assigned_to", BigInteger),
        Column("created_by", BigInteger),
        Column("created_at", DateTime),
        Column("deleted_at", DateTime),
        Column("complexity", String(20)),
        Column("difficulty", String(20)),
    )
    Table(
        "stickers",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("name", String(40)),
        Column("data", JSON),
    )
    Table("task_sticker_map", metadata, Column("task_id", Integer), Column("sticker_id", Integer))
    return metadata


@pytest_asyncio.fixture
async def test_db() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        await connection.run_sync(core_schema().create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    today = date.today()
    event_time = datetime.combine(today - timedelta(days=2), datetime.min.time()).replace(hour=9)
    async with factory() as session:
        session.add_all(
            [
                ActionLog(
                    id=1,
                    user_id=1001,
                    action_type="task.created",
                    entity_type="task",
                    entity_id=7001,
                    project_id=41,
                    board_id=81,
                    company_id=51,
                    metadata_json={
                        "task_id": 7001,
                        "column_id": 11,
                        "assigned_to": 1001,
                        "is_final": False,
                    },
                    created_at=event_time,
                ),
                ActionLog(
                    id=2,
                    user_id=1002,
                    action_type="task.moved",
                    entity_type="task",
                    entity_id=7001,
                    project_id=41,
                    board_id=81,
                    company_id=51,
                    metadata_json={
                        "task_id": 7001,
                        "old_column_id": 11,
                        "new_column_id": 12,
                        "is_final": True,
                    },
                    created_at=event_time + timedelta(days=1, hours=2),
                ),
                ActionLog(
                    id=3,
                    user_id=1001,
                    action_type="comment.added",
                    entity_type="comment",
                    entity_id=8010,
                    project_id=41,
                    board_id=81,
                    company_id=51,
                    metadata_json={"comment_id": 8010},
                    created_at=event_time + timedelta(days=1, hours=3),
                ),
                ActionLog(
                    id=4,
                    user_id=1002,
                    action_type="project.member_added",
                    entity_type="project",
                    entity_id=41,
                    project_id=41,
                    board_id=None,
                    company_id=51,
                    metadata_json={"member_user_id": 1002},
                    created_at=event_time + timedelta(days=1, hours=4),
                ),
            ]
        )
        await session.execute(
            insert(core_schema().tables["users"]),
            [
                {"id": 1001, "username": "alice"},
                {"id": 1002, "username": "bob"},
                {"id": 9001, "username": "admin"},
            ],
        )
        await session.execute(
            insert(core_schema().tables["project"]),
            [{"id": 41, "name": "Project 41", "type": "kanban", "owner_id": 1001}],
        )
        await session.execute(
            insert(core_schema().tables["board"]),
            [{"id": 81, "project_id": 41, "name": "Board 81"}],
        )
        await session.execute(
            insert(core_schema().tables["board_columns"]),
            [
                {
                    "id": 11,
                    "board_id": 81,
                    "label": "Ready",
                    "name": "Ready",
                    "is_final": False,
                    "sort_order": 1,
                },
                {
                    "id": 12,
                    "board_id": 81,
                    "label": "Done",
                    "name": "Done",
                    "is_final": True,
                    "sort_order": 2,
                },
            ],
        )
        await session.execute(
            insert(core_schema().tables["company"]),
            [{"id": 51, "name": "Company 51", "status": "active"}],
        )
        await session.execute(
            insert(core_schema().tables["project_user"]),
            [
                {"project_id": 41, "user_id": 1001, "role": "owner", "joined_at": event_time},
                {"project_id": 41, "user_id": 1002, "role": "member", "joined_at": event_time},
            ],
        )
        await session.execute(
            insert(core_schema().tables["company_member"]),
            [
                {"company_id": 51, "user_id": 1001, "role": "owner", "joined_at": event_time},
                {"company_id": 51, "user_id": 1002, "role": "member", "joined_at": event_time},
            ],
        )
        await session.execute(insert(core_schema().tables["roles"]), [{"id": 1, "name": "admin"}])
        await session.execute(
            insert(core_schema().tables["user_roles"]), [{"user_id": 9001, "role_id": 1}]
        )
        await session.execute(
            insert(core_schema().tables["tasks"]),
            [
                {
                    "id": 7001,
                    "board_id": 81,
                    "column_id": 12,
                    "assigned_to": 1001,
                    "created_by": 1001,
                    "created_at": event_time,
                    "deleted_at": None,
                    "complexity": "5",
                    "difficulty": "3",
                },
            ],
        )
        session.add_all(
            [
                TaskDwellTime(
                    task_id=7001,
                    column_id=11,
                    project_id=41,
                    board_id=81,
                    entered_at=event_time,
                    left_at=event_time + timedelta(days=1),
                    dwell_seconds=86400,
                    user_id=1001,
                ),
                UserTaskLoad(
                    user_id=1001,
                    project_id=41,
                    date=today,
                    total_tasks=2,
                    active_tasks=1,
                    completed_tasks=1,
                ),
                UserTaskLoad(
                    user_id=1002,
                    project_id=41,
                    date=today,
                    total_tasks=1,
                    active_tasks=1,
                    completed_tasks=0,
                ),
                KtuRecord(
                    user_id=1001,
                    project_id=41,
                    period_start=today.replace(day=1),
                    period_end=today,
                    user_sp_sum=5,
                    total_sp_sum=8,
                    ktu_value=62.5,
                    calculated_at=datetime.utcnow(),
                ),
                KtuRecord(
                    user_id=1002,
                    project_id=41,
                    period_start=today.replace(day=1),
                    period_end=today,
                    user_sp_sum=3,
                    total_sp_sum=8,
                    ktu_value=37.5,
                    calculated_at=datetime.utcnow(),
                ),
                AnalyticsSummary(
                    scope_type="project",
                    scope_id=41,
                    metric_key="total_actions",
                    metric_value=4,
                    period_start=None,
                    period_end=None,
                    calculated_at=datetime.utcnow(),
                ),
            ]
        )
        await session.commit()
    yield factory
    await engine.dispose()


@pytest.fixture
def auth_settings(monkeypatch: pytest.MonkeyPatch) -> str:
    from app.config import settings

    monkeypatch.setattr(settings, "jwt_algorithm", "HS256")
    monkeypatch.setattr(settings, "jwt_secret", "test-signing-key-with-at-least-thirty-two-bytes")
    monkeypatch.setattr(settings, "jwt_issuer", "")
    monkeypatch.setattr(settings, "jwt_audience", "")
    monkeypatch.setattr(settings, "analytics_cache_ttl", 60)
    return settings.jwt_secret


@pytest_asyncio.fixture
async def client(
    test_db: async_sessionmaker[AsyncSession],
    auth_settings: str,
) -> AsyncIterator[tuple[httpx.AsyncClient, FakeRedis, Any]]:
    async def override_session() -> AsyncIterator[AsyncSession]:
        async with test_db() as session:
            yield session

    redis = FakeRedis()
    app.state.redis = redis
    app.dependency_overrides[dependencies.session_context] = override_session
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://analytics.test"
    ) as http_client:
        yield http_client, redis, auth_settings
    app.dependency_overrides.clear()


def make_token(
    secret: str, user_id: int = 1001, *, roles: list[str] | None = None, expires: int = 3600
) -> str:
    import time

    claims: dict[str, Any] = {"sub": str(user_id), "exp": int(time.time()) + expires}
    if roles:
        claims["roles"] = roles
    return jwt.encode(claims, secret, algorithm="HS256")
