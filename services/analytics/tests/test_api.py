from datetime import date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.routers import admin
from app.infrastructure.models import KtuRecord
from tests.conftest import core_schema, make_token

PERIOD_READ_ROUTES = [
    ("/api/analytics/users/1001/summary", False),
    ("/api/analytics/users/1001/actions", False),
    ("/api/analytics/users/1001/task-load", False),
    ("/api/analytics/users/1001/projects", False),
    ("/api/analytics/users/1001/companies", False),
    ("/api/analytics/projects/41/summary", False),
    ("/api/analytics/projects/41/dwell-time", False),
    ("/api/analytics/projects/41/ktu", False),
    ("/api/analytics/boards/81/summary", False),
    ("/api/analytics/boards/81/dwell-time", False),
    ("/api/analytics/companies/51/summary", False),
    ("/api/analytics/companies/51/members", False),
    ("/api/analytics/system/summary", True),
    ("/api/analytics/system/actions", True),
    ("/api/analytics/ktu/projects/41", False),
    ("/api/analytics/ktu/users/1001", False),
]


@pytest.mark.asyncio
async def test_all_analytics_read_routes_and_dto_shapes(client: Any) -> None:
    http, redis, secret = client
    user_headers = {"Authorization": f"Bearer {make_token(secret)}"}
    admin_headers = {"Authorization": f"Bearer {make_token(secret, 9001)}"}

    user_summary = await http.get("/api/analytics/users/1001/summary", headers=user_headers)
    assert user_summary.status_code == 200
    assert user_summary.json()["item"]["userId"] == 1001
    assert user_summary.json()["item"]["totalActions"] == 2
    assert user_summary.json()["item"]["taskLoad"] == {"total": 2, "active": 1, "completed": 1}
    assert user_summary.json()["item"]["activeProjects"] == 1
    assert user_summary.json()["item"]["companies"] == 1

    actions = await http.get(
        "/api/analytics/users/1001/actions?page=1&perPage=1", headers=user_headers
    )
    assert actions.status_code == 200
    assert len(actions.json()["items"]) == 1
    assert actions.json()["meta"] == {"page": 1, "perPage": 1, "total": 2}

    task_load = await http.get("/api/analytics/users/1001/task-load", headers=user_headers)
    assert task_load.json()["items"][0]["total"] == 2

    user_projects = await http.get("/api/analytics/users/1001/projects", headers=user_headers)
    assert user_projects.json()["item"]["projectCount"] == 1
    assert user_projects.json()["item"]["boardCount"] == 1

    user_companies = await http.get("/api/analytics/users/1001/companies", headers=user_headers)
    assert user_companies.json()["item"]["companies"][0]["companyId"] == 51

    project_summary = await http.get("/api/analytics/projects/41/summary", headers=user_headers)
    assert project_summary.json()["item"]["projectName"] == "Project 41"
    assert project_summary.json()["item"]["totalActions"] == 4

    project_dwell = await http.get("/api/analytics/projects/41/dwell-time", headers=user_headers)
    assert project_dwell.json() == {
        "items": [
            {
                "columnId": 11,
                "columnName": "Ready",
                "avgDwellSeconds": 86400,
                "avgDwellHuman": "1 day",
                "taskCount": 1,
            },
            {
                "columnId": 12,
                "columnName": "Done",
                "avgDwellSeconds": None,
                "avgDwellHuman": "final",
                "taskCount": 0,
            },
        ]
    }

    project_ktu = await http.get("/api/analytics/projects/41/ktu", headers=user_headers)
    assert len(project_ktu.json()["items"]) == 2
    assert project_ktu.json()["items"][0]["ktu"] == 62.5

    company_summary = await http.get("/api/analytics/companies/51/summary", headers=user_headers)
    assert company_summary.json()["item"]["memberCount"] == 2
    company_members = await http.get("/api/analytics/companies/51/members", headers=user_headers)
    assert len(company_members.json()["items"]) == 2
    assert {row["userId"] for row in company_members.json()["items"]} == {1001, 1002}

    board_summary = await http.get("/api/analytics/boards/81/summary", headers=user_headers)
    assert board_summary.json()["item"]["boardName"] == "Board 81"
    board_dwell = await http.get("/api/analytics/boards/81/dwell-time", headers=user_headers)
    assert board_dwell.status_code == 200 and len(board_dwell.json()["items"]) == 2

    system_summary = await http.get("/api/analytics/system/summary", headers=admin_headers)
    assert system_summary.json()["item"]["totalActions"] == 4
    system_actions = await http.get(
        "/api/analytics/system/actions?page=1&perPage=3", headers=admin_headers
    )
    assert system_actions.json()["meta"]["total"] == 4
    assert len(system_actions.json()["items"]) == 3

    ktu_project = await http.get("/api/analytics/ktu/projects/41", headers=user_headers)
    ktu_user = await http.get("/api/analytics/ktu/users/1001", headers=user_headers)
    assert len(ktu_project.json()["items"]) == 2
    assert ktu_user.json()["items"][0]["userId"] == 1001
    assert any(call[0] == "setex" for call in redis.calls)


@pytest.mark.asyncio
async def test_auth_validation_errors_and_missing_entities(client: Any) -> None:
    http, _, secret = client
    headers = {"Authorization": f"Bearer {make_token(secret)}"}
    no_auth = await http.get("/api/analytics/users/1001/summary")
    assert no_auth.status_code == 401
    assert set(no_auth.json()["error"]) >= {"code", "message"}

    missing_user = await http.get("/api/analytics/users/9999/summary", headers=headers)
    assert missing_user.status_code == 404
    missing_project = await http.get("/api/analytics/projects/9999/summary", headers=headers)
    assert missing_project.status_code == 404
    missing_board = await http.get("/api/analytics/boards/9999/summary", headers=headers)
    assert missing_board.status_code == 404
    missing_company = await http.get("/api/analytics/companies/9999/summary", headers=headers)
    assert missing_company.status_code == 404

    bad_period = await http.get(
        "/api/analytics/users/1001/summary?period_start=2026-12-14&period_end=2026-12-12",
        headers=headers,
    )
    assert bad_period.status_code == 400
    invalid_date = await http.get(
        "/api/analytics/users/1001/summary?period_start=yesterday", headers=headers
    )
    assert invalid_date.status_code == 422
    invalid_page = await http.get("/api/analytics/users/1001/actions?page=0", headers=headers)
    assert invalid_page.status_code == 422
    invalid_limit = await http.get("/api/analytics/users/1001/actions?perPage=101", headers=headers)
    assert invalid_limit.status_code == 422

    regular_system = await http.get("/api/analytics/system/summary", headers=headers)
    assert regular_system.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize(("path", "admin_only"), PERIOD_READ_ROUTES)
async def test_every_period_read_route_rejects_reversed_period(
    client: Any, path: str, admin_only: bool
) -> None:
    http, _, secret = client
    user_id = 9001 if admin_only else 1001
    headers = {"Authorization": f"Bearer {make_token(secret, user_id)}"}
    response = await http.get(
        path + "?period_start=2026-01-03&period_end=2026-01-02", headers=headers
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == 400


@pytest.mark.asyncio
@pytest.mark.parametrize(("path", "admin_only"), PERIOD_READ_ROUTES)
async def test_every_period_read_route_accepts_an_empty_historical_period(
    client: Any, path: str, admin_only: bool
) -> None:
    http, _, secret = client
    user_id = 9001 if admin_only else 1001
    headers = {"Authorization": f"Bearer {make_token(secret, user_id)}"}
    response = await http.get(
        path + "?period_start=2001-02-03&period_end=2001-02-09", headers=headers
    )
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_soft_left_project_membership_is_not_reported_as_active(
    client: Any,
    test_db: async_sessionmaker[Any],
) -> None:
    http, _, secret = client
    headers = {"Authorization": f"Bearer {make_token(secret)}"}
    schema = core_schema()
    async with test_db() as session:
        await session.execute(
            insert(schema.tables["project"]),
            [{"id": 42, "name": "Former project", "type": "kanban", "owner_id": 1001}],
        )
        await session.execute(
            insert(schema.tables["board"]),
            [{"id": 82, "project_id": 42, "name": "Former board"}],
        )
        await session.execute(
            insert(schema.tables["project_user"]),
            [
                {
                    "project_id": 42,
                    "user_id": 1001,
                    "role": "member",
                    "joined_at": datetime(2026, 11, 3, 10, 30),
                    "is_left": True,
                    "left_at": datetime(2026, 11, 17, 15, 45),
                }
            ],
        )
        await session.commit()

    projects = await http.get("/api/analytics/users/1001/projects", headers=headers)
    summary = await http.get("/api/analytics/users/1001/summary", headers=headers)
    assert projects.status_code == summary.status_code == 200
    assert projects.json()["item"]["projectCount"] == 1
    assert projects.json()["item"]["boardCount"] == 1
    assert summary.json()["item"]["activeProjects"] == 1


@pytest.mark.asyncio
async def test_ktu_date_filter_uses_period_overlap(
    client: Any, test_db: async_sessionmaker[Any]
) -> None:
    http, _, secret = client
    today = date.today()
    token_headers = {"Authorization": f"Bearer {make_token(secret)}"}
    async with test_db() as session:
        session.add(
            KtuRecord(
                user_id=1001,
                project_id=41,
                period_start=today - timedelta(days=2),
                period_end=today,
                user_sp_sum=2,
                total_sp_sum=4,
                ktu_value=50,
                calculated_at=datetime.utcnow(),
            )
        )
        await session.commit()
    response = await http.get(
        f"/api/analytics/ktu/users/1001?period_start={today.isoformat()}",
        headers=token_headers,
    )
    assert response.status_code == 200
    assert len(response.json()["items"]) == 2


@pytest.mark.asyncio
async def test_health_and_openapi_are_available(client: Any) -> None:
    http, _, secret = client
    health = await http.get("/api/analytics/health")
    assert health.status_code == 200
    assert health.json()["item"]["database"] == "ok"
    schema = await http.get("/api/analytics/openapi.json")
    assert schema.status_code == 200
    document = schema.json()
    assert "/api/analytics/rebuild" in document["paths"]
    assert "ErrorResponse" in document["components"]["schemas"]


@pytest.mark.asyncio
async def test_health_reports_degraded_when_redis_is_unavailable(
    client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    http, redis, _ = client

    async def unavailable() -> bool:
        raise OSError("isolated Redis outage")

    monkeypatch.setattr(redis, "ping", unavailable)
    response = await http.get("/api/analytics/health")
    assert response.status_code == 200
    assert response.json()["item"] == {
        "status": "degraded",
        "database": "ok",
        "redis": "unavailable",
    }


@pytest.mark.asyncio
async def test_health_returns_503_when_mysql_is_unavailable(client: Any) -> None:
    from app.api import dependencies
    from app.main import app

    http, _, _ = client

    class UnavailableSession:
        async def execute(self, *_: Any, **__: Any) -> None:
            raise SQLAlchemyError("isolated MySQL outage")

    async def failing_session() -> Any:
        yield UnavailableSession()

    previous = app.dependency_overrides[dependencies.session_context]
    app.dependency_overrides[dependencies.session_context] = failing_session
    try:
        response = await http.get("/api/analytics/health")
    finally:
        app.dependency_overrides[dependencies.session_context] = previous
    assert response.status_code == 503
    assert response.json()["error"]["code"] == 503


@pytest.mark.asyncio
async def test_admin_rebuild_validates_before_queuing_and_returns_202(
    client: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    http, _, secret = client
    headers = {"Authorization": f"Bearer {make_token(secret, 9001)}"}
    scheduled: list[tuple[str, Any]] = []

    async def fake_rebuild(job_id: str, request: Any) -> None:
        scheduled.append((job_id, request))

    monkeypatch.setattr(admin, "run_rebuild", fake_rebuild)
    invalid = await http.post(
        "/api/analytics/rebuild",
        json={"period_start": "2026-12-14", "period_end": "2026-12-12"},
        headers=headers,
    )
    assert invalid.status_code == 400
    accepted = await http.post(
        "/api/analytics/rebuild",
        json={"project_id": 41},
        headers=headers,
    )
    assert accepted.status_code == 202
    assert accepted.json()["item"]["status"] == "accepted"
    assert len(scheduled) == 1
