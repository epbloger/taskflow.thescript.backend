import asyncio
import calendar
import json
import logging
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.calculators.dwell_time import DwellTimeCalculator
from app.calculators.ktu import KtuCalculator
from app.calculators.summary import SummaryCalculator
from app.calculators.task_load import TaskLoadCalculator
from app.errors import AnalyticsError, validate_period
from app.infrastructure.core_reader import CoreReader
from app.infrastructure.models import (
    ActionLog,
    AnalyticsSummary,
    KtuRecord,
    TaskDwellTime,
    UserTaskLoad,
)
from app.infrastructure.repositories import (
    AnalyticsSummaryRepository,
    KtuRepository,
    UserTaskLoadRepository,
)

logger = logging.getLogger("analytics.rebuild")


class RebuildService:
    BATCH_SIZE = 1000
    CALCULATORS = frozenset({"dwell_time", "task_load", "ktu", "summary"})

    def __init__(self, core_reader: CoreReader | None = None):
        self._lock = asyncio.Lock()
        self.core_reader = core_reader or CoreReader()
        self.dwell = DwellTimeCalculator()
        self.task_load = TaskLoadCalculator()
        self.ktu = KtuCalculator()
        self.summary = SummaryCalculator()

    async def rebuild(
        self,
        session: AsyncSession,
        project_id: int | None = None,
        period_start: date | None = None,
        period_end: date | None = None,
        redis: Any | None = None,
        calculators: frozenset[str] | None = None,
    ) -> dict[str, int]:
        validate_period(period_start, period_end)
        if calculators is not None:
            unknown = calculators - self.CALCULATORS
            if unknown:
                raise ValueError(f"Unknown analytics calculators: {sorted(unknown)}")
            calculators = calculators | {"summary"}
        async with self._lock:
            mysql_lock = await self.acquire_database_lock(session)
            try:
                result = await self._rebuild(
                    session, project_id, period_start, period_end, calculators
                )
                await session.commit()
                if redis is not None:
                    await self.refresh_redis_summaries(redis, session, period_start, period_end)
                return result
            except Exception:
                await session.rollback()
                raise
            finally:
                if mysql_lock:
                    try:
                        await self.release_database_lock(session)
                    except Exception:
                        logger.exception("Could not release the analytics rebuild lock")

    async def _rebuild(
        self,
        session: AsyncSession,
        project_id: int | None,
        period_start: date | None,
        period_end: date | None,
        calculators: frozenset[str] | None,
    ) -> dict[str, int]:
        is_event_rebuild = calculators is not None
        all_events = await self.read_events_in_batches(
            session, None if is_event_rebuild else project_id
        )
        selected_events = [
            event
            for event in all_events
            if self.in_period(event["created_at"], period_start, period_end)
        ]

        if calculators is None or "dwell_time" in calculators:
            intervals = self.dwell.build_intervals(all_events)
            intervals = [
                row for row in intervals if self.in_interval_period(row, period_start, period_end)
            ]
        else:
            intervals = await self.read_existing_dwell_time(session, period_start, period_end)

        if calculators is None or "task_load" in calculators:
            load_rows = self.task_load.daily_snapshots(all_events)
            load_rows = [
                row for row in load_rows if self.in_period(row["date"], period_start, period_end)
            ]
        else:
            load_rows = await self.read_existing_task_load(session, period_start, period_end)

        ktu_rows: list[dict[str, Any]] = []
        project_ids = (
            await self.core_reader.project_ids(session)
            if is_event_rebuild or project_id is None
            else [project_id]
        )
        if calculators is not None and "ktu" not in calculators:
            ktu_rows = await self.read_existing_ktu(session, period_start, period_end)
        elif project_ids:
            for current_project_id in project_ids:
                periods = await self.ktu_periods(
                    session,
                    current_project_id,
                    period_start,
                    period_end,
                )
                for start, end in periods:
                    tasks = await self.core_reader.ktu_tasks(
                        session, current_project_id, start, end
                    )
                    calculated = self.ktu.calculate(tasks)
                    ktu_rows.extend(
                        [
                            {
                                **row,
                                "project_id": current_project_id,
                                "period_start": start,
                                "period_end": end,
                                "calculated_at": datetime.utcnow(),
                            }
                            for row in calculated
                        ]
                    )

        project_members: list[dict[str, Any]] = []
        company_members: list[dict[str, Any]] = []
        for current_project_id in project_ids:
            project_members.extend(
                await self.core_reader.project_members(session, current_project_id)
            )
        if project_id is None or is_event_rebuild:
            for company_id in await self.core_reader.company_ids(session):
                for member in await self.core_reader.company_members(session, company_id):
                    company_members.append({**member, "company_id": company_id})

        summary_rows = self.summary.calculate(
            selected_events,
            dwell_intervals=intervals,
            task_load_rows=load_rows,
            ktu_rows=ktu_rows,
            project_members=project_members,
            company_members=company_members,
        )
        if not is_event_rebuild:
            summary_rows = self.summary_scopes(summary_rows, project_id)
        now = datetime.utcnow()
        for row in summary_rows:
            row["metric_value"] = Decimal(row["metric_value"])
            row["period_start"] = period_start
            row["period_end"] = period_end
            row["calculated_at"] = now

        await self.clear_derived(session, project_id, period_start, period_end, calculators)
        if calculators is None or "dwell_time" in calculators:
            session.add_all([TaskDwellTime(**row) for row in intervals])
        if calculators is None or "task_load" in calculators:
            await UserTaskLoadRepository().upsert_many(session, load_rows)
        if calculators is None or "ktu" in calculators:
            await KtuRepository().upsert_many(session, ktu_rows)
        await AnalyticsSummaryRepository().upsert_many(session, summary_rows)
        await session.flush()
        return {
            "action_logs": len(selected_events),
            "dwell_intervals": len(intervals),
            "task_load_rows": len(load_rows),
            "ktu_rows": len(ktu_rows),
            "summary_rows": len(summary_rows),
        }

    async def read_events_in_batches(
        self, session: AsyncSession, project_id: int | None
    ) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        last_created_at: datetime | None = None
        last_id = 0
        while True:
            query = select(ActionLog).order_by(ActionLog.created_at, ActionLog.id)
            if project_id is not None:
                query = query.where(ActionLog.project_id == project_id)
            if last_created_at is not None:
                query = query.where(
                    (ActionLog.created_at > last_created_at)
                    | ((ActionLog.created_at == last_created_at) & (ActionLog.id > last_id))
                )
            rows = list((await session.scalars(query.limit(self.BATCH_SIZE))).all())
            if not rows:
                break
            events.extend(self.event_dict(row) for row in rows)
            last_created_at = rows[-1].created_at
            last_id = rows[-1].id
            if len(rows) < self.BATCH_SIZE:
                break
        return events

    async def read_existing_dwell_time(
        self, session: AsyncSession, period_start: date | None, period_end: date | None
    ) -> list[dict[str, Any]]:
        query = select(TaskDwellTime)
        if period_start is not None:
            query = query.where(
                (TaskDwellTime.left_at.is_(None))
                | (TaskDwellTime.left_at >= datetime.combine(period_start, datetime.min.time()))
            )
        if period_end is not None:
            query = query.where(
                TaskDwellTime.entered_at <= datetime.combine(period_end, datetime.max.time())
            )
        rows = (await session.scalars(query)).all()
        return [
            {
                "task_id": row.task_id,
                "column_id": row.column_id,
                "project_id": row.project_id,
                "board_id": row.board_id,
                "entered_at": row.entered_at,
                "left_at": row.left_at,
                "dwell_seconds": row.dwell_seconds,
                "user_id": row.user_id,
            }
            for row in rows
        ]

    async def read_existing_task_load(
        self, session: AsyncSession, period_start: date | None, period_end: date | None
    ) -> list[dict[str, Any]]:
        query = select(UserTaskLoad)
        if period_start is not None:
            query = query.where(UserTaskLoad.date >= period_start)
        if period_end is not None:
            query = query.where(UserTaskLoad.date <= period_end)
        rows = (await session.scalars(query)).all()
        return [
            {
                "user_id": row.user_id,
                "project_id": row.project_id,
                "date": row.date,
                "total_tasks": row.total_tasks,
                "active_tasks": row.active_tasks,
                "completed_tasks": row.completed_tasks,
            }
            for row in rows
        ]

    async def read_existing_ktu(
        self, session: AsyncSession, period_start: date | None, period_end: date | None
    ) -> list[dict[str, Any]]:
        query = select(KtuRecord)
        if period_start is not None:
            query = query.where(KtuRecord.period_end >= period_start)
        if period_end is not None:
            query = query.where(KtuRecord.period_start <= period_end)
        rows = (await session.scalars(query)).all()
        return [
            {
                "user_id": row.user_id,
                "project_id": row.project_id,
                "period_start": row.period_start,
                "period_end": row.period_end,
                "user_sp_sum": row.user_sp_sum,
                "total_sp_sum": row.total_sp_sum,
                "ktu_value": row.ktu_value,
                "calculated_at": row.calculated_at,
            }
            for row in rows
        ]

    async def refresh_redis_summaries(
        self,
        redis: Any,
        session: AsyncSession,
        period_start: date | None,
        period_end: date | None,
    ) -> None:
        try:
            response_keys = [key async for key in redis.scan_iter(match="analytics:cache:*")]
            if response_keys:
                await redis.delete(*response_keys)
            filters: list[Any] = []
            if period_start is None and period_end is None:
                filters.extend(
                    [AnalyticsSummary.period_start.is_(None), AnalyticsSummary.period_end.is_(None)]
                )
            else:
                if period_start is not None:
                    filters.append(AnalyticsSummary.period_start == period_start)
                if period_end is not None:
                    filters.append(AnalyticsSummary.period_end == period_end)
            rows = (await session.scalars(select(AnalyticsSummary).where(*filters))).all()
            grouped: dict[tuple[str, int], dict[str, float]] = {}
            for row in rows:
                key = (row.scope_type, row.scope_id)
                grouped.setdefault(key, {})[row.metric_key] = float(row.metric_value)
            start_key = period_start.isoformat() if period_start else "all"
            end_key = period_end.isoformat() if period_end else "all"
            for (scope_type, scope_id), values in grouped.items():
                cache_key = f"analytics:summary:{scope_type}:{scope_id}:{start_key}:{end_key}"
                await redis.setex(
                    cache_key,
                    300,
                    json.dumps(values, separators=(",", ":")),
                )
        except Exception:
            logger.warning("Could not refresh analytics Redis snapshots", exc_info=True)

    async def clear_derived(
        self,
        session: AsyncSession,
        project_id: int | None,
        period_start: date | None,
        period_end: date | None,
        calculators: frozenset[str] | None = None,
    ) -> None:
        selected = self.CALCULATORS if calculators is None else calculators
        is_event_rebuild = calculators is not None
        dwell_delete = delete(TaskDwellTime)
        load_delete = delete(UserTaskLoad)
        ktu_delete = delete(KtuRecord)
        summary_delete = delete(AnalyticsSummary)
        if project_id is not None and not is_event_rebuild:
            dwell_delete = dwell_delete.where(TaskDwellTime.project_id == project_id)
            load_delete = load_delete.where(UserTaskLoad.project_id == project_id)
            ktu_delete = ktu_delete.where(KtuRecord.project_id == project_id)
            boards = await self.core_reader.boards_for_project(session, project_id)
            board_ids = [int(board["id"]) for board in boards]
            scope_filters = [
                (AnalyticsSummary.scope_type == "project")
                & (AnalyticsSummary.scope_id == project_id)
            ]
            if board_ids:
                scope_filters.append(
                    (AnalyticsSummary.scope_type == "board")
                    & (AnalyticsSummary.scope_id.in_(board_ids))
                )
            summary_delete = summary_delete.where(or_(*scope_filters))

        if period_start is not None:
            dwell_delete = dwell_delete.where(
                (TaskDwellTime.left_at.is_(None))
                | (TaskDwellTime.left_at >= datetime.combine(period_start, datetime.min.time()))
            )
            load_delete = load_delete.where(UserTaskLoad.date >= period_start)
            ktu_delete = ktu_delete.where(KtuRecord.period_end >= period_start)
        if period_end is not None:
            dwell_delete = dwell_delete.where(
                TaskDwellTime.entered_at <= datetime.combine(period_end, datetime.max.time())
            )
            load_delete = load_delete.where(UserTaskLoad.date <= period_end)
            ktu_delete = ktu_delete.where(KtuRecord.period_start <= period_end)
        if period_start is not None or period_end is not None:
            summary_filters: list[ColumnElement[bool]] = [
                AnalyticsSummary.period_start.is_not(None),
                AnalyticsSummary.period_end.is_not(None),
            ]
            if period_start is not None:
                summary_filters.append(AnalyticsSummary.period_end >= period_start)
            if period_end is not None:
                summary_filters.append(AnalyticsSummary.period_start <= period_end)
            summary_delete = summary_delete.where(*summary_filters)
        if "dwell_time" in selected:
            await session.execute(dwell_delete)
        if "task_load" in selected:
            await session.execute(load_delete)
        if "ktu" in selected:
            await session.execute(ktu_delete)
        await session.execute(summary_delete)

    async def acquire_database_lock(self, session: AsyncSession) -> bool:
        bind = session.get_bind()
        if bind.dialect.name != "mysql":
            return False
        result = await session.execute(text("SELECT GET_LOCK('taskflow.analytics.rebuild', 10)"))
        if result.scalar_one_or_none() != 1:
            raise AnalyticsError(503, "Another analytics rebuild is already running")
        return True

    async def release_database_lock(self, session: AsyncSession) -> None:
        await session.execute(text("SELECT RELEASE_LOCK('taskflow.analytics.rebuild')"))

    @staticmethod
    def event_dict(row: ActionLog) -> dict[str, Any]:
        return {
            "id": row.id,
            "user_id": row.user_id,
            "action_type": row.action_type,
            "entity_type": row.entity_type,
            "entity_id": row.entity_id,
            "project_id": row.project_id,
            "board_id": row.board_id,
            "company_id": row.company_id,
            "metadata": row.metadata_json,
            "created_at": row.created_at,
        }

    @staticmethod
    def in_period(value: Any, start: date | None, end: date | None) -> bool:
        if isinstance(value, datetime):
            value = value.date()
        if start is not None and value < start:
            return False
        return end is None or value <= end

    async def ktu_periods(
        self,
        session: AsyncSession,
        project_id: int,
        start: date | None,
        end: date | None,
    ) -> list[tuple[date, date]]:
        today = date.today()
        first_date = await self.core_reader.first_project_task_date(session, project_id)
        if first_date is None:
            return []
        if start is not None or end is not None:
            period_start = start or first_date
            period_end = end or today
            return [(period_start, period_end)] if period_start <= period_end else []

        month_start = first_date.replace(day=1)
        periods: list[tuple[date, date]] = []
        while month_start <= today:
            month_end = date(
                month_start.year,
                month_start.month,
                calendar.monthrange(month_start.year, month_start.month)[1],
            )
            periods.append((month_start, min(month_end, today)))
            if month_start.month == 12:
                month_start = date(month_start.year + 1, 1, 1)
            else:
                month_start = date(month_start.year, month_start.month + 1, 1)
        return periods

    @staticmethod
    def summary_scopes(rows: list[dict[str, Any]], project_id: int | None) -> list[dict[str, Any]]:
        if project_id is None:
            return rows
        return [row for row in rows if row["scope_type"] in {"project", "board"}]

    @staticmethod
    def in_interval_period(row: dict[str, Any], start: date | None, end: date | None) -> bool:
        entered_at = row["entered_at"]
        left_at = row.get("left_at")
        if end is not None and entered_at.date() > end:
            return False
        if start is not None and left_at is not None and left_at.date() < start:
            return False
        return True
