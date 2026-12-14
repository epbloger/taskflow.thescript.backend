import asyncio
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.infrastructure.models import AnalyticsSummary, KtuRecord, TaskDwellTime, UserTaskLoad
from app.orchestration.rebuild_service import RebuildService


@pytest.mark.asyncio
async def test_rebuild_is_idempotent_and_rebuilds_all_derivatives(
    test_db: async_sessionmaker[AsyncSession],
) -> None:
    service = RebuildService()
    async with test_db() as session:
        first = await service.rebuild(session)
        first_dwell = list(
            (await session.scalars(select(TaskDwellTime).order_by(TaskDwellTime.entered_at))).all()
        )
        first_load = list(
            (await session.scalars(select(UserTaskLoad).order_by(UserTaskLoad.date))).all()
        )
        first_ktu = list((await session.scalars(select(KtuRecord))).all())
        assert first["action_logs"] == 4
        assert first["dwell_intervals"] == 2
        assert first["ktu_rows"] == 1
        assert first_dwell[0].dwell_seconds == 93_600
        assert first_dwell[-1].left_at is None
        assert first_load[-1].date == date.today()
        assert first_ktu[0].ktu_value == 100

        second = await service.rebuild(session)
        second_dwell = list(
            (await session.scalars(select(TaskDwellTime).order_by(TaskDwellTime.entered_at))).all()
        )
        second_load = list(
            (await session.scalars(select(UserTaskLoad).order_by(UserTaskLoad.date))).all()
        )
        second_ktu = list((await session.scalars(select(KtuRecord))).all())
        assert second == first
        assert [(row.task_id, row.column_id, row.dwell_seconds) for row in second_dwell] == [
            (row.task_id, row.column_id, row.dwell_seconds) for row in first_dwell
        ]
        assert [
            (row.user_id, row.project_id, row.date, row.total_tasks) for row in second_load
        ] == [(row.user_id, row.project_id, row.date, row.total_tasks) for row in first_load]
        assert [(row.user_id, row.project_id, row.ktu_value) for row in second_ktu] == [
            (row.user_id, row.project_id, row.ktu_value) for row in first_ktu
        ]


@pytest.mark.asyncio
async def test_summary_only_rebuild_reuses_existing_calculator_rows(
    test_db: async_sessionmaker[AsyncSession],
) -> None:
    service = RebuildService()
    async with test_db() as session:
        await service.rebuild(session)
        before_dwell = list((await session.scalars(select(TaskDwellTime))).all())
        before_load = list((await session.scalars(select(UserTaskLoad))).all())
        before_ktu = list((await session.scalars(select(KtuRecord))).all())

        result = await service.rebuild(session, calculators=frozenset({"summary"}))

        after_dwell = list((await session.scalars(select(TaskDwellTime))).all())
        after_load = list((await session.scalars(select(UserTaskLoad))).all())
        after_ktu = list((await session.scalars(select(KtuRecord))).all())
        assert result["dwell_intervals"] == len(before_dwell)
        assert result["task_load_rows"] == len(before_load)
        assert result["ktu_rows"] == len(before_ktu)
        assert after_dwell == before_dwell
        assert after_load == before_load
        assert after_ktu == before_ktu


@pytest.mark.asyncio
async def test_period_rebuild_preserves_derived_rows_outside_period(
    test_db: async_sessionmaker[AsyncSession],
) -> None:
    service = RebuildService()
    async with test_db() as session:
        await service.rebuild(session)
        latest_date = date.today()
        retained_load = await session.scalar(
            select(func.count()).select_from(UserTaskLoad).where(UserTaskLoad.date == latest_date)
        )
        retained_interval = await session.scalar(
            select(func.count())
            .select_from(TaskDwellTime)
            .where(TaskDwellTime.entered_at >= latest_date - timedelta(days=1))
        )
        target_day = latest_date - timedelta(days=2)
        await service.rebuild(
            session, project_id=41, period_start=target_day, period_end=target_day
        )
        after_load = await session.scalar(
            select(func.count()).select_from(UserTaskLoad).where(UserTaskLoad.date == latest_date)
        )
        after_interval = await session.scalar(
            select(func.count())
            .select_from(TaskDwellTime)
            .where(TaskDwellTime.entered_at >= latest_date - timedelta(days=1))
        )
        assert after_load == retained_load
        assert after_interval == retained_interval
        period_summary = await session.scalar(
            select(func.count())
            .select_from(AnalyticsSummary)
            .where(AnalyticsSummary.period_start == target_day)
        )
        assert period_summary > 0


@pytest.mark.asyncio
async def test_two_rebuild_calls_are_serialized_without_duplicate_rows(
    test_db: async_sessionmaker[AsyncSession],
) -> None:
    service = RebuildService()

    async def rebuild_once() -> dict[str, int]:
        async with test_db() as session:
            return await service.rebuild(session)

    results = await asyncio.gather(rebuild_once(), rebuild_once())
    assert results[0] == results[1]
    async with test_db() as session:
        load_count = await session.scalar(select(func.count()).select_from(UserTaskLoad))
        assert load_count == results[0]["task_load_rows"]
