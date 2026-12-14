from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.infrastructure.models import (
    AnalyticsSummary,
    TaskDwellTime,
    UserTaskLoad,
)
from app.infrastructure.repositories import (
    ActionLogRepository,
    AnalyticsSummaryRepository,
    KtuRepository,
    TaskDwellTimeRepository,
    UserTaskLoadRepository,
)


@pytest.mark.asyncio
async def test_action_log_repository_filters_paginates_and_aggregates(
    test_db: async_sessionmaker[AsyncSession],
) -> None:
    repository = ActionLogRepository()
    async with test_db() as session:
        rows, total = await repository.list_actions(
            session,
            scope_type="project",
            scope_id=41,
            page=1,
            per_page=2,
        )
        assert total == 4
        assert len(rows) == 2
        assert rows[0].created_at >= rows[1].created_at
        assert await repository.aggregate_by_action_type(
            session, scope_type="project", scope_id=41
        ) == {
            "comment.added": 1,
            "project.member_added": 1,
            "task.created": 1,
            "task.moved": 1,
        }
        daily = await repository.aggregate_by_period(
            session, "day", scope_type="project", scope_id=41
        )
        assert sum(row["count"] for row in daily) == 4
        monthly = await repository.aggregate_by_period(
            session, "month", scope_type="project", scope_id=41
        )
        assert monthly


@pytest.mark.asyncio
async def test_derived_repositories_upsert_and_read_with_fresh_values(
    test_db: async_sessionmaker[AsyncSession],
) -> None:
    today = date.today()
    now = datetime.combine(today, datetime.min.time()).replace(hour=13, minute=20)
    async with test_db() as session:
        load_repository = UserTaskLoadRepository()
        load = {
            "user_id": 6510,
            "project_id": 7650,
            "date": today,
            "total_tasks": 6,
            "active_tasks": 4,
            "completed_tasks": 2,
        }
        await load_repository.upsert_many(session, [load])
        await load_repository.upsert_many(session, [{**load, "total_tasks": 7, "active_tasks": 5}])
        assert (
            await session.scalar(
                select(func.count())
                .select_from(UserTaskLoad)
                .where(UserTaskLoad.user_id == 6510, UserTaskLoad.project_id == 7650)
            )
            == 1
        )
        assert await load_repository.average(
            session, user_id=6510, project_id=7650, period_start=today, period_end=today
        ) == {"total": 7.0, "active": 5.0, "completed": 2.0}

        ktu_repository = KtuRepository()
        ktu = {
            "user_id": 6510,
            "project_id": 7650,
            "period_start": today.replace(day=1),
            "period_end": today,
            "user_sp_sum": Decimal("2.50"),
            "total_sp_sum": Decimal("7.50"),
            "ktu_value": Decimal("33.33"),
            "calculated_at": now,
        }
        await ktu_repository.upsert_many(session, [ktu])
        await ktu_repository.upsert_many(session, [{**ktu, "ktu_value": Decimal("40.00")}])
        ktu_rows = await ktu_repository.by_project(session, 7650, today.replace(day=1), today)
        assert len(ktu_rows) == 1
        assert ktu_rows[0].ktu_value == Decimal("40.00")
        assert (await ktu_repository.by_user(session, 6510))[0].project_id == 7650

        summary_repository = AnalyticsSummaryRepository()
        summary = {
            "scope_type": "user",
            "scope_id": 6510,
            "metric_key": "total_actions",
            "metric_value": Decimal("12"),
            "period_start": None,
            "period_end": None,
            "calculated_at": now,
        }
        await summary_repository.upsert_many(session, [summary])
        await summary_repository.upsert_many(session, [{**summary, "metric_value": Decimal("13")}])
        assert (
            await session.scalar(
                select(func.count())
                .select_from(AnalyticsSummary)
                .where(AnalyticsSummary.scope_type == "user", AnalyticsSummary.scope_id == 6510)
            )
            == 1
        )
        assert await summary_repository.read(session, scope_type="user", scope_id=6510) == {
            "total_actions": Decimal("13.0000")
        }


@pytest.mark.asyncio
async def test_dwell_repository_closes_and_averages_intervals(
    test_db: async_sessionmaker[AsyncSession],
) -> None:
    repository = TaskDwellTimeRepository()
    entered_at = datetime(2026, 12, 9, 8)
    async with test_db() as session:
        first = await repository.open_interval(
            session,
            task_id=8801,
            column_id=881,
            project_id=882,
            board_id=883,
            entered_at=entered_at,
            user_id=510,
        )
        duplicate = await repository.open_interval(
            session,
            task_id=8801,
            column_id=881,
            project_id=882,
            board_id=883,
            entered_at=entered_at,
            user_id=510,
        )
        assert first is duplicate
        closed = await repository.close_interval(
            session,
            task_id=8801,
            column_id=881,
            left_at=entered_at + timedelta(hours=4),
        )
        assert closed == 1
        averages = await repository.averages(session, scope_type="project", scope_id=882)
        assert averages == [{"column_id": 881, "avg_dwell_seconds": 14_400.0, "task_count": 1}]
        row = await session.scalar(select(TaskDwellTime).where(TaskDwellTime.task_id == 8801))
        assert row is not None and row.dwell_seconds == 14_400
