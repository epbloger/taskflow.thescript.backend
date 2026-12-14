import asyncio
import json
import os
import subprocess
import uuid
from collections.abc import AsyncIterator
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import httpx
import jwt
import pytest
import pytest_asyncio
from redis.asyncio import Redis
from sqlalchemy import func, insert, select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api import dependencies
from app.config import settings
from app.infrastructure.cache import RedisResponseCache
from app.infrastructure.models import ActionLog, AnalyticsSummary, Base, TaskDwellTime
from app.main import app
from app.orchestration.event_processor import EventProcessor
from app.orchestration.rebuild_service import RebuildService
from app.worker import ensure_consumer_group, pending_entries, process_entry, reconcile_action_log
from tests.conftest import core_schema

TEST_ID_BASE = 1_000_000 + int(uuid.uuid4().hex[:8], 16) % 1_000_000_000
TEST_USER_ID = TEST_ID_BASE + 1
TEST_PROJECT_ID = TEST_ID_BASE + 101
TEST_BOARD_ID = TEST_ID_BASE + 201
TEST_READY_COLUMN_ID = TEST_ID_BASE + 301
TEST_DONE_COLUMN_ID = TEST_ID_BASE + 302
TEST_TASK_ID = TEST_ID_BASE + 401
TEST_E2E_TASK_ID = TEST_ID_BASE + 601
TEST_CREATED_ACTION_ID = TEST_ID_BASE + 501
TEST_MOVED_ACTION_ID = TEST_ID_BASE + 502
TEST_MISSED_ACTION_ID = TEST_ID_BASE + 503


@pytest_asyncio.fixture
async def mysql_sessions() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    dsn = os.getenv("ANALYTICS_TEST_MYSQL_DSN")
    if not dsn:
        pytest.skip("Set ANALYTICS_TEST_MYSQL_DSN to run isolated MySQL tests")
    engine = create_async_engine(dsn, pool_pre_ping=True, pool_size=4)
    schema = core_schema()
    async with engine.begin() as connection:
        await connection.run_sync(schema.drop_all)
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
        await connection.run_sync(schema.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    today = date.today()
    started_at = datetime.combine(today - timedelta(days=1), datetime.min.time()).replace(hour=9)
    async with sessions() as session:
        await session.execute(
            insert(schema.tables["users"]), [{"id": TEST_USER_ID, "username": "qa"}]
        )
        await session.execute(
            insert(schema.tables["project"]),
            [
                {
                    "id": TEST_PROJECT_ID,
                    "name": "QA Project",
                    "type": "kanban",
                    "owner_id": TEST_USER_ID,
                }
            ],
        )
        await session.execute(
            insert(schema.tables["board"]),
            [{"id": TEST_BOARD_ID, "project_id": TEST_PROJECT_ID, "name": "QA Board"}],
        )
        await session.execute(
            insert(schema.tables["board_columns"]),
            [
                {
                    "id": TEST_READY_COLUMN_ID,
                    "board_id": TEST_BOARD_ID,
                    "label": "Ready",
                    "name": "Ready",
                    "is_final": False,
                    "sort_order": 1,
                },
                {
                    "id": TEST_DONE_COLUMN_ID,
                    "board_id": TEST_BOARD_ID,
                    "label": "Done",
                    "name": "Done",
                    "is_final": True,
                    "sort_order": 2,
                },
            ],
        )
        await session.execute(
            insert(schema.tables["tasks"]),
            [
                {
                    "id": TEST_TASK_ID,
                    "board_id": TEST_BOARD_ID,
                    "column_id": TEST_DONE_COLUMN_ID,
                    "assigned_to": TEST_USER_ID,
                    "created_by": TEST_USER_ID,
                    "created_at": started_at,
                    "deleted_at": None,
                    "complexity": "4.5",
                    "difficulty": "2",
                },
                {
                    "id": TEST_E2E_TASK_ID,
                    "board_id": TEST_BOARD_ID,
                    "column_id": TEST_READY_COLUMN_ID,
                    "assigned_to": TEST_USER_ID,
                    "created_by": TEST_USER_ID,
                    "created_at": datetime.combine(today, datetime.min.time()).replace(hour=13),
                    "deleted_at": None,
                    "complexity": None,
                    "difficulty": None,
                },
            ],
        )
        session.add_all(
            [
                ActionLog(
                    id=TEST_CREATED_ACTION_ID,
                    user_id=TEST_USER_ID,
                    action_type="task.created",
                    entity_type="task",
                    entity_id=TEST_TASK_ID,
                    project_id=TEST_PROJECT_ID,
                    board_id=TEST_BOARD_ID,
                    company_id=None,
                    metadata_json={
                        "task_id": TEST_TASK_ID,
                        "column_id": TEST_READY_COLUMN_ID,
                        "assigned_to": TEST_USER_ID,
                        "is_final": False,
                    },
                    created_at=started_at,
                ),
                ActionLog(
                    id=TEST_MOVED_ACTION_ID,
                    user_id=TEST_USER_ID,
                    action_type="task.moved",
                    entity_type="task",
                    entity_id=TEST_TASK_ID,
                    project_id=TEST_PROJECT_ID,
                    board_id=TEST_BOARD_ID,
                    company_id=None,
                    metadata_json={
                        "task_id": TEST_TASK_ID,
                        "old_column_id": TEST_READY_COLUMN_ID,
                        "new_column_id": TEST_DONE_COLUMN_ID,
                        "is_final": True,
                    },
                    created_at=started_at + timedelta(hours=5),
                ),
            ]
        )
        await session.commit()
    yield sessions
    await engine.dispose()


@pytest.mark.asyncio
async def test_real_mysql_rebuild_and_concurrent_idempotency(
    mysql_sessions: async_sessionmaker[AsyncSession],
) -> None:
    async def rebuild_once() -> dict[str, int]:
        # Separate instances leave the MySQL advisory lock as the only
        # serialization mechanism, matching independent worker processes.
        service = RebuildService()
        async with mysql_sessions() as session:
            return await service.rebuild(session, project_id=TEST_PROJECT_ID)

    first, second = await asyncio.gather(rebuild_once(), rebuild_once())
    assert first == second
    async with mysql_sessions() as session:
        rows = list(
            (
                await session.scalars(
                    select(TaskDwellTime).where(TaskDwellTime.project_id == TEST_PROJECT_ID)
                )
            ).all()
        )
        assert len(rows) == 2
        by_column = {row.column_id: row for row in rows}
        assert by_column[TEST_READY_COLUMN_ID].task_id == TEST_TASK_ID
        assert by_column[TEST_READY_COLUMN_ID].dwell_seconds == 18_000
        assert by_column[TEST_DONE_COLUMN_ID].left_at is None


@pytest.mark.asyncio
async def test_mysql_rebuild_allows_same_second_reentry_after_restore(
    mysql_sessions: async_sessionmaker[AsyncSession],
) -> None:
    task_id = TEST_ID_BASE + 901
    entered_at = datetime(2026, 12, 15, 11, 42, 18)
    actions = [
        (901, "task.created", {"task_id": task_id, "column_id": TEST_READY_COLUMN_ID}),
        (902, "task.moved", {"task_id": task_id, "new_column_id": TEST_DONE_COLUMN_ID}),
        (903, "task.deleted", {"task_id": task_id}),
        (904, "task.restored", {"task_id": task_id, "column_id": TEST_READY_COLUMN_ID}),
    ]
    async with mysql_sessions() as session:
        session.add_all(
            [
                ActionLog(
                    id=TEST_ID_BASE + action_id,
                    user_id=TEST_USER_ID,
                    action_type=action_type,
                    entity_type="task",
                    entity_id=task_id,
                    project_id=TEST_PROJECT_ID,
                    board_id=TEST_BOARD_ID,
                    company_id=None,
                    metadata_json=metadata,
                    created_at=entered_at,
                )
                for action_id, action_type, metadata in actions
            ]
        )
        await session.commit()

    async with mysql_sessions() as session:
        await RebuildService().rebuild(session)

    async with mysql_sessions() as session:
        rows = list(
            (
                await session.scalars(
                    select(TaskDwellTime)
                    .where(TaskDwellTime.task_id == task_id)
                    .order_by(TaskDwellTime.id)
                )
            ).all()
        )
    assert [row.column_id for row in rows] == [
        TEST_READY_COLUMN_ID,
        TEST_DONE_COLUMN_ID,
        TEST_READY_COLUMN_ID,
    ]
    assert [row.entered_at for row in rows] == [entered_at] * 3
    assert [row.left_at for row in rows] == [entered_at, entered_at, None]
    assert [row.dwell_seconds for row in rows] == [0, 0, None]


@pytest.mark.asyncio
async def test_real_redis_stream_to_mysql_materialized_views(
    mysql_sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis_url = os.getenv("ANALYTICS_TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("Set ANALYTICS_TEST_REDIS_URL to run isolated Redis tests")
    stream = f"analytics:test:{uuid.uuid4().hex}"
    group = f"analytics-test-{uuid.uuid4().hex}"
    monkeypatch.setattr(settings, "analytics_redis_stream", stream)
    monkeypatch.setattr(settings, "analytics_redis_group", group)
    redis = Redis.from_url(redis_url, decode_responses=True)
    try:
        await ensure_consumer_group(redis)
        await redis.xadd(
            stream,
            {"payload": json.dumps({"action_type": "task.moved", "project_id": TEST_PROJECT_ID})},
        )
        claimed = await pending_entries(redis, "mysql-redis-test")
        assert claimed == []
        messages = await redis.xreadgroup(group, "mysql-redis-test", {stream: ">"}, count=1)
        message_id, fields = messages[0][1][0]
        assert await process_entry(
            redis,
            mysql_sessions,
            EventProcessor(RebuildService()),  # type: ignore[arg-type]
            message_id,
            fields,
        )
        async with mysql_sessions() as session:
            count = await session.scalar(
                select(func.count())
                .select_from(TaskDwellTime)
                .where(TaskDwellTime.project_id == TEST_PROJECT_ID)
            )
            assert count == 2
        assert await pending_entries(redis, "mysql-redis-test") == []
    finally:
        await redis.xgroup_destroy(stream, group)
        await redis.delete(stream)
        await redis.aclose()


@pytest.mark.asyncio
async def test_real_mysql_redis_http_api_and_response_cache(
    mysql_sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis_url = os.getenv("ANALYTICS_TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("Set ANALYTICS_TEST_REDIS_URL to run isolated Redis tests")

    monkeypatch.setattr(settings, "jwt_algorithm", "HS256")
    monkeypatch.setattr(settings, "jwt_secret", "isolated-integration-test-key-32-bytes-long")
    monkeypatch.setattr(settings, "jwt_issuer", "")
    monkeypatch.setattr(settings, "jwt_audience", "")
    monkeypatch.setattr(settings, "analytics_cache_ttl", 60)

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with mysql_sessions() as session:
            yield session

    redis = Redis.from_url(redis_url, decode_responses=True)
    token = jwt.encode(
        {"sub": str(TEST_USER_ID), "exp": int(datetime.now().timestamp()) + 600},
        settings.jwt_secret,
        algorithm="HS256",
    )
    headers = {"Authorization": f"Bearer {token}"}
    app.state.redis = redis
    app.dependency_overrides[dependencies.session_context] = override_session
    transport = httpx.ASGITransport(app=app)
    try:
        assert await redis.ping()
        async with httpx.AsyncClient(
            transport=transport, base_url="http://analytics.test"
        ) as client:
            health = await client.get("/api/analytics/health")
            assert health.status_code == 200
            assert health.json()["item"] == {
                "status": "healthy",
                "database": "ok",
                "redis": "ok",
            }

            first = await client.get(
                f"/api/analytics/projects/{TEST_PROJECT_ID}/summary", headers=headers
            )
            second = await client.get(
                f"/api/analytics/projects/{TEST_PROJECT_ID}/summary", headers=headers
            )
            assert first.status_code == second.status_code == 200
            assert first.json() == second.json()
            assert first.json()["item"]["projectName"] == "QA Project"
            assert first.json()["item"]["totalActions"] == 2

        cache_key, _ = RedisResponseCache.cache_key(
            {
                "type": "http",
                "method": "GET",
                "path": f"/api/analytics/projects/{TEST_PROJECT_ID}/summary",
                "headers": [(b"authorization", headers["Authorization"].encode())],
                "query_string": b"",
            }
        )
        assert await redis.get(cache_key) is not None
        await redis.delete(cache_key)
    finally:
        app.dependency_overrides.pop(dependencies.session_context, None)
        await redis.aclose()


@pytest.mark.asyncio
async def test_real_mysql_action_log_reconciliation_recovers_missed_redis_publish(
    mysql_sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    redis_url = os.getenv("ANALYTICS_TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("Set ANALYTICS_TEST_REDIS_URL to run isolated Redis tests")
    stream = f"analytics:recovery:{uuid.uuid4().hex}"
    monkeypatch.setattr(settings, "analytics_redis_stream", stream)
    redis = Redis.from_url(redis_url, decode_responses=True)
    try:
        async with mysql_sessions() as session:
            session.add(
                ActionLog(
                    id=TEST_MISSED_ACTION_ID,
                    user_id=TEST_USER_ID,
                    action_type="comment.added",
                    entity_type="comment",
                    entity_id=TEST_MISSED_ACTION_ID,
                    project_id=TEST_PROJECT_ID,
                    board_id=TEST_BOARD_ID,
                    company_id=None,
                    metadata_json={"comment_id": TEST_MISSED_ACTION_ID},
                    created_at=datetime.combine(date.today(), datetime.min.time()),
                )
            )
            await session.commit()

        await reconcile_action_log(redis, mysql_sessions, EventProcessor(RebuildService(), redis))
        async with mysql_sessions() as session:
            total_actions = await session.scalar(
                select(AnalyticsSummary.metric_value).where(
                    AnalyticsSummary.scope_type == "project",
                    AnalyticsSummary.scope_id == TEST_PROJECT_ID,
                    AnalyticsSummary.metric_key == "total_actions",
                    AnalyticsSummary.period_start.is_(None),
                    AnalyticsSummary.period_end.is_(None),
                )
            )
            assert total_actions == 3
        summary_cache = f"analytics:summary:project:{TEST_PROJECT_ID}:all:all"
        assert await redis.get(summary_cache) is not None
        await redis.delete(summary_cache)
    finally:
        await redis.aclose()


@pytest.mark.asyncio
async def test_php_event_flows_through_redis_worker_mysql_and_fastapi(
    mysql_sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if os.getenv("ANALYTICS_TEST_PHP_E2E") != "1":
        pytest.skip("Set ANALYTICS_TEST_PHP_E2E=1 and ANALYTICS_TEST_PHP_IMAGE for PHP E2E")
    redis_url = os.getenv("ANALYTICS_TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("Set ANALYTICS_TEST_REDIS_URL to run isolated Redis tests")

    mysql_url = make_url(os.environ["ANALYTICS_TEST_MYSQL_DSN"])
    mysql_host = mysql_url.host or "127.0.0.1"
    if mysql_host in {"127.0.0.1", "localhost"}:
        mysql_host = "host.docker.internal"
    database_dsn = (
        f"mysql:host={mysql_host};port={mysql_url.port or 3306};dbname={mysql_url.database}"
    )
    redis_parts = urlsplit(redis_url)
    e2e_redis_url = urlunsplit(redis_parts._replace(path="/0"))
    redis_parts = urlsplit(e2e_redis_url)
    php_redis_host = redis_parts.hostname or "127.0.0.1"
    if php_redis_host in {"127.0.0.1", "localhost"}:
        php_redis_host = "host.docker.internal"
    stream = f"analytics:php-e2e:{uuid.uuid4().hex}"
    group = f"analytics-php-e2e-{uuid.uuid4().hex}"
    monkeypatch.setattr(settings, "analytics_redis_stream", stream)
    monkeypatch.setattr(settings, "analytics_redis_group", group)
    monkeypatch.setattr(settings, "jwt_algorithm", "HS256")
    monkeypatch.setattr(settings, "jwt_secret", "php-e2e-test-key-with-more-than-32-bytes")
    monkeypatch.setattr(settings, "jwt_issuer", "")
    monkeypatch.setattr(settings, "jwt_audience", "")

    repo_root = Path(__file__).resolve().parents[3]
    default_runtime = repo_root.parent / "Codex-Analytics-QA" / "runtime"
    runtime_root = Path(os.getenv("ANALYTICS_TEST_RUNTIME_DIR", str(default_runtime)))
    runtime_root.mkdir(parents=True, exist_ok=True)
    php_image = os.getenv("ANALYTICS_TEST_PHP_IMAGE", "codex-pr148-php01:local")
    source_mount = f"{repo_root.as_posix()}:/app:ro"
    runtime_mount = f"{runtime_root.as_posix()}:/app/runtime"
    php_env = {
        "APP_NAME": "analytics-e2e",
        "APP_ENV": "prod",
        "APP_DEBUG": "false",
        "COOKIE_VALIDATION_KEY": "analytics-e2e-cookie-key",
        "DB_DSN": database_dsn,
        "DB_USERNAME": mysql_url.username or "root",
        "DB_PASSWORD": mysql_url.password or "",
        "MAILER_SCHEME": "smtp",
        "MAILER_HOST": "localhost",
        "MAILER_PORT": "25",
        "MAILER_USERNAME": "",
        "MAILER_PASSWORD": "",
        "MAILER_ENCRYPTION": "",
        "REDIS_HOST": php_redis_host,
        "REDIS_PORT": str(redis_parts.port or 6379),
        "REDIS_PASSWORD": redis_parts.password or "",
        "ANALYTICS_REDIS_STREAM": stream,
        "ANALYTICS_E2E_TASK_ID": str(TEST_E2E_TASK_ID),
        "ANALYTICS_E2E_USER_ID": str(TEST_USER_ID),
        "ANALYTICS_E2E_BOARD_ID": str(TEST_BOARD_ID),
        "ANALYTICS_E2E_COLUMN_ID": str(TEST_READY_COLUMN_ID),
    }
    docker_command = [
        "docker",
        "run",
        "--rm",
        "--add-host",
        "host.docker.internal:host-gateway",
        "--volume",
        source_mount,
        "--volume",
        runtime_mount,
        "--workdir",
        "/app",
    ]
    for key, value in php_env.items():
        docker_command.extend(["--env", f"{key}={value}"])
    docker_command.extend(
        [
            php_image,
            "php",
            "services/analytics/tests/fixtures/php_dispatch_task_created.php",
        ]
    )
    result = subprocess.run(docker_command, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, f"PHP event dispatch failed:\n{result.stdout}\n{result.stderr}"

    redis = Redis.from_url(e2e_redis_url, decode_responses=True)
    group_created = False

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with mysql_sessions() as session:
            yield session

    try:
        await ensure_consumer_group(redis)
        group_created = True
        messages = await redis.xreadgroup(group, "php-e2e-worker", {stream: ">"}, count=1)
        assert messages and messages[0][1]
        message_id, fields = messages[0][1][0]
        event = json.loads(fields["payload"])
        assert event["event_type"] == "task.created"
        assert event["entity_id"] == TEST_E2E_TASK_ID
        assert await process_entry(
            redis,
            mysql_sessions,
            EventProcessor(RebuildService(), redis),  # type: ignore[arg-type]
            message_id,
            fields,
        )

        app.state.redis = redis
        app.dependency_overrides[dependencies.session_context] = override_session
        token = jwt.encode(
            {"sub": str(TEST_USER_ID), "exp": int(datetime.now().timestamp()) + 600},
            settings.jwt_secret,
            algorithm="HS256",
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://analytics.e2e"
        ) as client:
            response = await client.get(
                f"/api/analytics/users/{TEST_USER_ID}/actions?perPage=100",
                headers={"Authorization": f"Bearer {token}"},
            )
        assert response.status_code == 200
        assert response.json()["meta"]["total"] == 3
        assert any(
            row["actionType"] == "task.created" and row["entityId"] == TEST_E2E_TASK_ID
            for row in response.json()["items"]
        )
    finally:
        app.dependency_overrides.pop(dependencies.session_context, None)
        if group_created:
            await redis.xgroup_destroy(stream, group)
        await redis.delete(stream)
        await redis.aclose()


@pytest.mark.asyncio
async def test_php_listeners_publish_all_supported_domain_events(
    mysql_sessions: async_sessionmaker[AsyncSession],
) -> None:
    if os.getenv("ANALYTICS_TEST_PHP_E2E") != "1":
        pytest.skip("Set ANALYTICS_TEST_PHP_E2E=1 and ANALYTICS_TEST_PHP_IMAGE for PHP E2E")
    redis_url = os.getenv("ANALYTICS_TEST_REDIS_URL")
    if not redis_url:
        pytest.skip("Set ANALYTICS_TEST_REDIS_URL to run isolated Redis tests")

    mysql_url = make_url(os.environ["ANALYTICS_TEST_MYSQL_DSN"])
    mysql_host = mysql_url.host or "127.0.0.1"
    if mysql_host in {"127.0.0.1", "localhost"}:
        mysql_host = "host.docker.internal"
    database_dsn = (
        f"mysql:host={mysql_host};port={mysql_url.port or 3306};dbname={mysql_url.database}"
    )
    redis_parts = urlsplit(redis_url)
    e2e_redis_url = urlunsplit(redis_parts._replace(path="/0"))
    redis_parts = urlsplit(e2e_redis_url)
    php_redis_host = redis_parts.hostname or "127.0.0.1"
    if php_redis_host in {"127.0.0.1", "localhost"}:
        php_redis_host = "host.docker.internal"
    stream = f"analytics:php-event-matrix:{uuid.uuid4().hex}"
    php_image = os.getenv("ANALYTICS_TEST_PHP_IMAGE", "codex-pr148-php01:local")
    repo_root = Path(__file__).resolve().parents[3]
    runtime_root = Path(
        os.getenv(
            "ANALYTICS_TEST_RUNTIME_DIR",
            str(repo_root.parent / "Codex-Analytics-QA" / "runtime"),
        )
    )
    runtime_root.mkdir(parents=True, exist_ok=True)
    php_env = {
        "APP_NAME": "analytics-e2e",
        "APP_ENV": "prod",
        "APP_DEBUG": "false",
        "COOKIE_VALIDATION_KEY": "analytics-e2e-cookie-key",
        "DB_DSN": database_dsn,
        "DB_USERNAME": mysql_url.username or "root",
        "DB_PASSWORD": mysql_url.password or "",
        "MAILER_SCHEME": "smtp",
        "MAILER_HOST": "localhost",
        "MAILER_PORT": "25",
        "MAILER_USERNAME": "",
        "MAILER_PASSWORD": "",
        "MAILER_ENCRYPTION": "",
        "REDIS_HOST": php_redis_host,
        "REDIS_PORT": str(redis_parts.port or 6379),
        "REDIS_PASSWORD": redis_parts.password or "",
        "ANALYTICS_REDIS_STREAM": stream,
        "ANALYTICS_E2E_TASK_ID": str(TEST_E2E_TASK_ID),
        "ANALYTICS_E2E_USER_ID": str(TEST_USER_ID),
        "ANALYTICS_E2E_OTHER_USER_ID": str(TEST_USER_ID + 1),
        "ANALYTICS_E2E_PROJECT_ID": str(TEST_PROJECT_ID),
        "ANALYTICS_E2E_BOARD_ID": str(TEST_BOARD_ID),
        "ANALYTICS_E2E_COLUMN_ID": str(TEST_READY_COLUMN_ID),
        "ANALYTICS_E2E_DONE_COLUMN_ID": str(TEST_DONE_COLUMN_ID),
        "ANALYTICS_E2E_COMPANY_ID": str(TEST_ID_BASE + 801),
        "ANALYTICS_E2E_COMMENT_ID": str(TEST_ID_BASE + 802),
        "ANALYTICS_E2E_STICKER_ID": str(TEST_ID_BASE + 803),
        "ANALYTICS_E2E_INVITATION_ID": str(TEST_ID_BASE + 804),
        "ANALYTICS_E2E_INTERVAL_BASE_ID": str(TEST_ID_BASE + 805),
    }
    docker_command = [
        "docker",
        "run",
        "--rm",
        "--add-host",
        "host.docker.internal:host-gateway",
        "--volume",
        f"{repo_root.as_posix()}:/app:ro",
        "--volume",
        f"{runtime_root.as_posix()}:/app/runtime",
        "--workdir",
        "/app",
    ]
    for key, value in php_env.items():
        docker_command.extend(["--env", f"{key}={value}"])
    docker_command.extend(
        [
            php_image,
            "php",
            "services/analytics/tests/fixtures/php_dispatch_analytics_event_matrix.php",
        ]
    )
    result = subprocess.run(docker_command, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, (
        f"PHP event matrix dispatch failed:\n{result.stdout}\n{result.stderr}"
    )

    expected_actions = [
        "task.created",
        "task.moved",
        "task.assigned",
        "task.updated",
        "task.deleted",
        "task.restored",
        "comment.added",
        "comment.updated",
        "task.sticker_attached",
        "timer.started",
        "timer.stopped",
        "interval.logged",
        "project.created",
        "project.member_added",
        "project.member_removed",
        "board.created",
        "project.invitation_accepted",
        "company.created",
        "company.member_added",
        "company.member_removed",
        "company.invitation_accepted",
    ]
    redis = Redis.from_url(e2e_redis_url, decode_responses=True)
    try:
        messages = await redis.xrange(stream)
        assert len(messages) == len(expected_actions)
        payloads = [json.loads(fields["payload"]) for _, fields in messages]
        assert [payload["event_type"] for payload in payloads] == expected_actions

        action_log_ids = [int(payload["action_log_id"]) for payload in payloads]
        async with mysql_sessions() as session:
            rows = (
                (await session.execute(select(ActionLog).where(ActionLog.id.in_(action_log_ids))))
                .scalars()
                .all()
            )
        rows_by_type = {row.action_type: row for row in rows}
        assert set(rows_by_type) == set(expected_actions)
        assert rows_by_type["task.moved"].metadata_json["old_column_id"] == TEST_READY_COLUMN_ID
        assert rows_by_type["task.moved"].metadata_json["new_column_id"] == TEST_DONE_COLUMN_ID
        assert rows_by_type["task.assigned"].metadata_json["new_assignee_id"] == TEST_USER_ID + 1
        assert rows_by_type["comment.added"].metadata_json["comment_id"] == TEST_ID_BASE + 802
        assert (
            rows_by_type["task.sticker_attached"].metadata_json["sticker_id"] == TEST_ID_BASE + 803
        )
        assert rows_by_type["timer.stopped"].metadata_json["duration_seconds"] == 120
        assert rows_by_type["interval.logged"].metadata_json["duration_seconds"] == 120
        assert (
            rows_by_type["project.invitation_accepted"].metadata_json["invitation_id"]
            == TEST_ID_BASE + 804
        )
        assert rows_by_type["company.created"].company_id == TEST_ID_BASE + 801
        assert rows_by_type["company.invitation_accepted"].company_id == TEST_ID_BASE + 801
    finally:
        await redis.delete(stream)
        await redis.aclose()
