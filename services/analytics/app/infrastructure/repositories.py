from datetime import date, datetime, timedelta
from typing import Any, Literal, cast

from sqlalchemy import func, select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.models import (
    ActionLog,
    AnalyticsSummary,
    KtuRecord,
    TaskDwellTime,
    UserTaskLoad,
)

ScopeType = Literal["user", "project", "board", "company", "system"]
PeriodUnit = Literal["day", "week", "month"]


class ActionLogRepository:
    SCOPE_COLUMNS = {
        "user": ActionLog.user_id,
        "project": ActionLog.project_id,
        "board": ActionLog.board_id,
        "company": ActionLog.company_id,
    }

    @classmethod
    def filters(
        cls,
        *,
        scope_type: ScopeType | None = None,
        scope_id: int | None = None,
        period_start: date | None = None,
        period_end: date | None = None,
        action_type: str | None = None,
    ) -> list[Any]:
        conditions: list[Any] = []
        if scope_type == "system":
            pass
        elif scope_type is not None:
            column = cls.SCOPE_COLUMNS[scope_type]
            if scope_id is not None:
                conditions.append(column == scope_id)
        if period_start is not None:
            conditions.append(
                ActionLog.created_at >= datetime.combine(period_start, datetime.min.time())
            )
        if period_end is not None:
            day_after = period_end + timedelta(days=1)
            conditions.append(
                ActionLog.created_at < datetime.combine(day_after, datetime.min.time())
            )
        if action_type is not None:
            conditions.append(ActionLog.action_type == action_type)
        return conditions

    async def list_actions(
        self,
        session: AsyncSession,
        *,
        scope_type: ScopeType | None = None,
        scope_id: int | None = None,
        period_start: date | None = None,
        period_end: date | None = None,
        page: int = 1,
        per_page: int = 100,
    ) -> tuple[list[ActionLog], int]:
        filters = self.filters(
            scope_type=scope_type,
            scope_id=scope_id,
            period_start=period_start,
            period_end=period_end,
        )
        total = int(
            await session.scalar(select(func.count()).select_from(ActionLog).where(*filters)) or 0
        )
        rows = (
            await session.scalars(
                select(ActionLog)
                .where(*filters)
                .order_by(ActionLog.created_at.desc(), ActionLog.id.desc())
                .offset((page - 1) * per_page)
                .limit(per_page)
            )
        ).all()
        return list(rows), total

    async def aggregate_by_action_type(
        self,
        session: AsyncSession,
        *,
        scope_type: ScopeType | None = None,
        scope_id: int | None = None,
        period_start: date | None = None,
        period_end: date | None = None,
    ) -> dict[str, int]:
        filters = self.filters(
            scope_type=scope_type,
            scope_id=scope_id,
            period_start=period_start,
            period_end=period_end,
        )
        rows = (
            await session.execute(
                select(ActionLog.action_type, func.count())
                .where(*filters)
                .group_by(ActionLog.action_type)
                .order_by(ActionLog.action_type)
            )
        ).all()
        return {action_type: int(count) for action_type, count in rows}

    async def aggregate_by_period(
        self,
        session: AsyncSession,
        unit: PeriodUnit,
        *,
        scope_type: ScopeType | None = None,
        scope_id: int | None = None,
        period_start: date | None = None,
        period_end: date | None = None,
    ) -> list[dict[str, Any]]:
        filters = self.filters(
            scope_type=scope_type,
            scope_id=scope_id,
            period_start=period_start,
            period_end=period_end,
        )
        dialect = session.get_bind().dialect.name
        if unit == "day":
            bucket = func.date(ActionLog.created_at)
        elif unit == "week":
            bucket = (
                func.yearweek(ActionLog.created_at, 3)
                if dialect == "mysql"
                else func.strftime("%Y-W%W", ActionLog.created_at)
            )
        elif unit == "month":
            bucket = (
                func.date_format(ActionLog.created_at, "%Y-%m")
                if dialect == "mysql"
                else func.strftime("%Y-%m", ActionLog.created_at)
            )
        else:
            raise ValueError(f"Unsupported aggregation unit: {unit}")
        rows = (
            await session.execute(
                select(bucket.label("period"), func.count().label("total"))
                .where(*filters)
                .group_by(bucket)
                .order_by(bucket)
            )
        ).all()
        return [{"period": str(period), "count": int(cast(Any, total))} for period, total in rows]


class TaskDwellTimeRepository:
    async def open_interval(
        self,
        session: AsyncSession,
        *,
        task_id: int,
        column_id: int,
        project_id: int,
        board_id: int,
        entered_at: datetime,
        user_id: int | None = None,
    ) -> TaskDwellTime:
        open_rows = list(
            (
                await session.scalars(
                    select(TaskDwellTime)
                    .where(TaskDwellTime.task_id == task_id, TaskDwellTime.left_at.is_(None))
                    .with_for_update()
                )
            ).all()
        )
        for row in open_rows:
            if row.column_id == column_id and row.entered_at == entered_at:
                return row
            if row.column_id != column_id:
                self.close_row(row, entered_at)
            else:
                return row
        row = TaskDwellTime(
            task_id=task_id,
            column_id=column_id,
            project_id=project_id,
            board_id=board_id,
            entered_at=entered_at,
            left_at=None,
            dwell_seconds=None,
            user_id=user_id,
        )
        session.add(row)
        await session.flush()
        return row

    async def close_interval(
        self,
        session: AsyncSession,
        *,
        task_id: int,
        column_id: int,
        left_at: datetime,
    ) -> int:
        rows = list(
            (
                await session.scalars(
                    select(TaskDwellTime)
                    .where(
                        TaskDwellTime.task_id == task_id,
                        TaskDwellTime.column_id == column_id,
                        TaskDwellTime.left_at.is_(None),
                    )
                    .with_for_update()
                )
            ).all()
        )
        for row in rows:
            self.close_row(row, left_at)
        await session.flush()
        return len(rows)

    async def averages(
        self,
        session: AsyncSession,
        *,
        scope_type: Literal["project", "board", "system"],
        scope_id: int | None = None,
        period_start: date | None = None,
        period_end: date | None = None,
    ) -> list[dict[str, Any]]:
        filters: list[Any] = [TaskDwellTime.dwell_seconds.is_not(None)]
        if scope_type == "project" and scope_id is not None:
            filters.append(TaskDwellTime.project_id == scope_id)
        elif scope_type == "board" and scope_id is not None:
            filters.append(TaskDwellTime.board_id == scope_id)
        if period_start is not None:
            filters.append(
                TaskDwellTime.entered_at >= datetime.combine(period_start, datetime.min.time())
            )
        if period_end is not None:
            day_after = period_end + timedelta(days=1)
            filters.append(
                TaskDwellTime.entered_at < datetime.combine(day_after, datetime.min.time())
            )
        rows = (
            await session.execute(
                select(
                    TaskDwellTime.column_id,
                    func.avg(TaskDwellTime.dwell_seconds),
                    func.count(TaskDwellTime.id),
                )
                .where(*filters)
                .group_by(TaskDwellTime.column_id)
                .order_by(TaskDwellTime.column_id)
            )
        ).all()
        return [
            {
                "column_id": int(cast(Any, column_id)),
                "avg_dwell_seconds": float(cast(Any, average)),
                "task_count": int(cast(Any, count)),
            }
            for column_id, average, count in rows
        ]

    @staticmethod
    def close_row(row: TaskDwellTime, left_at: datetime) -> None:
        row.left_at = left_at
        row.dwell_seconds = max(0, int((left_at - row.entered_at).total_seconds()))


class UserTaskLoadRepository:
    async def upsert_many(self, session: AsyncSession, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        values = [
            {
                "user_id": row["user_id"],
                "project_id": row.get("project_id"),
                "date": row["date"],
                "total_tasks": row["total_tasks"],
                "active_tasks": row["active_tasks"],
                "completed_tasks": row["completed_tasks"],
            }
            for row in rows
        ]
        nullable = [row for row in values if row["project_id"] is None]
        values = [row for row in values if row["project_id"] is not None]
        dialect = session.get_bind().dialect.name
        if dialect == "mysql" and values:
            statement: Any = mysql_insert(UserTaskLoad).values(values)
            statement = statement.on_duplicate_key_update(
                total_tasks=statement.inserted.total_tasks,
                active_tasks=statement.inserted.active_tasks,
                completed_tasks=statement.inserted.completed_tasks,
            )
            await session.execute(statement)
        elif dialect == "sqlite" and values:
            statement = sqlite_insert(UserTaskLoad).values(values)
            statement = statement.on_conflict_do_update(
                index_elements=["user_id", "project_id", "date"],
                set_={
                    "total_tasks": statement.excluded.total_tasks,
                    "active_tasks": statement.excluded.active_tasks,
                    "completed_tasks": statement.excluded.completed_tasks,
                },
            )
            await session.execute(statement)
        elif values:
            for value in values:
                current = await session.scalar(
                    select(UserTaskLoad).where(
                        UserTaskLoad.user_id == value["user_id"],
                        UserTaskLoad.project_id == value["project_id"],
                        UserTaskLoad.date == value["date"],
                    )
                )
                if current is None:
                    session.add(UserTaskLoad(**value))
                else:
                    for key in ("total_tasks", "active_tasks", "completed_tasks"):
                        setattr(current, key, value[key])
            await session.flush()
        # MySQL UNIQUE indexes allow multiple NULL values. RebuildService serializes these
        # rows with its MySQL advisory lock; a null-safe lookup keeps sequential retries idempotent.
        for value in nullable:
            current = await session.scalar(
                select(UserTaskLoad)
                .where(
                    UserTaskLoad.user_id == value["user_id"],
                    UserTaskLoad.project_id.is_(None),
                    UserTaskLoad.date == value["date"],
                )
                .with_for_update()
            )
            if current is None:
                session.add(UserTaskLoad(**value))
            else:
                current.total_tasks = value["total_tasks"]
                current.active_tasks = value["active_tasks"]
                current.completed_tasks = value["completed_tasks"]
        await session.flush()

    async def series(
        self,
        session: AsyncSession,
        *,
        user_id: int,
        project_id: int | None = None,
        period_start: date | None = None,
        period_end: date | None = None,
    ) -> list[UserTaskLoad]:
        filters: list[Any] = [UserTaskLoad.user_id == user_id]
        if project_id is not None:
            filters.append(UserTaskLoad.project_id == project_id)
        if period_start is not None:
            filters.append(UserTaskLoad.date >= period_start)
        if period_end is not None:
            filters.append(UserTaskLoad.date <= period_end)
        rows = (
            await session.scalars(select(UserTaskLoad).where(*filters).order_by(UserTaskLoad.date))
        ).all()
        return list(rows)

    async def average(
        self,
        session: AsyncSession,
        *,
        user_id: int,
        project_id: int | None = None,
        period_start: date | None = None,
        period_end: date | None = None,
    ) -> dict[str, float | None]:
        filters: list[Any] = [UserTaskLoad.user_id == user_id]
        if project_id is not None:
            filters.append(UserTaskLoad.project_id == project_id)
        if period_start is not None:
            filters.append(UserTaskLoad.date >= period_start)
        if period_end is not None:
            filters.append(UserTaskLoad.date <= period_end)
        row = (
            await session.execute(
                select(
                    func.avg(UserTaskLoad.total_tasks),
                    func.avg(UserTaskLoad.active_tasks),
                    func.avg(UserTaskLoad.completed_tasks),
                ).where(*filters)
            )
        ).one()
        return {
            "total": float(row[0]) if row[0] is not None else None,
            "active": float(row[1]) if row[1] is not None else None,
            "completed": float(row[2]) if row[2] is not None else None,
        }


class KtuRepository:
    async def upsert_many(self, session: AsyncSession, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        dialect = session.get_bind().dialect.name
        if dialect == "mysql":
            statement: Any = mysql_insert(KtuRecord).values(rows)
            statement = statement.on_duplicate_key_update(
                user_sp_sum=statement.inserted.user_sp_sum,
                total_sp_sum=statement.inserted.total_sp_sum,
                ktu_value=statement.inserted.ktu_value,
                calculated_at=statement.inserted.calculated_at,
            )
        elif dialect == "sqlite":
            statement = sqlite_insert(KtuRecord).values(rows)
            statement = statement.on_conflict_do_update(
                index_elements=["user_id", "project_id", "period_start", "period_end"],
                set_={
                    "user_sp_sum": statement.excluded.user_sp_sum,
                    "total_sp_sum": statement.excluded.total_sp_sum,
                    "ktu_value": statement.excluded.ktu_value,
                    "calculated_at": statement.excluded.calculated_at,
                },
            )
        else:
            await self._merge(
                session, KtuRecord, rows, ("user_id", "project_id", "period_start", "period_end")
            )
            return
        await session.execute(statement)

    async def by_project(
        self,
        session: AsyncSession,
        project_id: int,
        period_start: date | None = None,
        period_end: date | None = None,
    ) -> list[KtuRecord]:
        filters: list[Any] = [KtuRecord.project_id == project_id]
        if period_start is not None:
            filters.append(KtuRecord.period_end >= period_start)
        if period_end is not None:
            filters.append(KtuRecord.period_start <= period_end)
        rows = (
            await session.scalars(
                select(KtuRecord)
                .where(*filters)
                .order_by(KtuRecord.user_id, KtuRecord.period_start)
            )
        ).all()
        return list(rows)

    async def by_user(
        self,
        session: AsyncSession,
        user_id: int,
        period_start: date | None = None,
        period_end: date | None = None,
    ) -> list[KtuRecord]:
        filters: list[Any] = [KtuRecord.user_id == user_id]
        if period_start is not None:
            filters.append(KtuRecord.period_end >= period_start)
        if period_end is not None:
            filters.append(KtuRecord.period_start <= period_end)
        rows = (
            await session.scalars(
                select(KtuRecord)
                .where(*filters)
                .order_by(KtuRecord.project_id, KtuRecord.period_start)
            )
        ).all()
        return list(rows)

    @staticmethod
    async def _merge(
        session: AsyncSession, model: Any, rows: list[dict[str, Any]], key_names: tuple[str, ...]
    ) -> None:
        for values in rows:
            filters = [getattr(model, key) == values[key] for key in key_names]
            current = await session.scalar(select(model).where(*filters))
            if current is None:
                session.add(model(**values))
            else:
                for key, value in values.items():
                    setattr(current, key, value)
        await session.flush()


class AnalyticsSummaryRepository:
    async def upsert_many(self, session: AsyncSession, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        nullable = [row for row in rows if row["period_start"] is None or row["period_end"] is None]
        rows = [
            row for row in rows if row["period_start"] is not None and row["period_end"] is not None
        ]
        dialect = session.get_bind().dialect.name
        if dialect == "mysql" and rows:
            statement: Any = mysql_insert(AnalyticsSummary).values(rows)
            statement = statement.on_duplicate_key_update(
                metric_value=statement.inserted.metric_value,
                calculated_at=statement.inserted.calculated_at,
            )
            await session.execute(statement)
        elif dialect == "sqlite" and rows:
            statement = sqlite_insert(AnalyticsSummary).values(rows)
            statement = statement.on_conflict_do_update(
                index_elements=[
                    "scope_type",
                    "scope_id",
                    "metric_key",
                    "period_start",
                    "period_end",
                ],
                set_={
                    "metric_value": statement.excluded.metric_value,
                    "calculated_at": statement.excluded.calculated_at,
                },
            )
            await session.execute(statement)
        elif rows:
            await KtuRepository._merge(
                session,
                AnalyticsSummary,
                rows,
                ("scope_type", "scope_id", "metric_key", "period_start", "period_end"),
            )
        # The schema keeps period columns nullable, whose UNIQUE behavior in MySQL permits
        # duplicate NULL keys. The full rebuild's advisory lock serializes these null-period rows.
        for value in nullable:
            filters = [
                AnalyticsSummary.scope_type == value["scope_type"],
                AnalyticsSummary.scope_id == value["scope_id"],
                AnalyticsSummary.metric_key == value["metric_key"],
                AnalyticsSummary.period_start.is_(None)
                if value["period_start"] is None
                else AnalyticsSummary.period_start == value["period_start"],
                AnalyticsSummary.period_end.is_(None)
                if value["period_end"] is None
                else AnalyticsSummary.period_end == value["period_end"],
            ]
            current = await session.scalar(
                select(AnalyticsSummary).where(*filters).with_for_update()
            )
            if current is None:
                session.add(AnalyticsSummary(**value))
            else:
                current.metric_value = value["metric_value"]
                current.calculated_at = value["calculated_at"]
        await session.flush()

    async def read(
        self,
        session: AsyncSession,
        *,
        scope_type: ScopeType,
        scope_id: int,
        period_start: date | None = None,
        period_end: date | None = None,
    ) -> dict[str, Any]:
        filters: list[Any] = [
            AnalyticsSummary.scope_type == scope_type,
            AnalyticsSummary.scope_id == scope_id,
        ]
        if period_start is None and period_end is None:
            filters.extend(
                [AnalyticsSummary.period_start.is_(None), AnalyticsSummary.period_end.is_(None)]
            )
        else:
            if period_start is not None:
                filters.append(AnalyticsSummary.period_end >= period_start)
            if period_end is not None:
                filters.append(AnalyticsSummary.period_start <= period_end)
        rows = (
            await session.scalars(
                select(AnalyticsSummary).where(*filters).order_by(AnalyticsSummary.metric_key)
            )
        ).all()
        return {row.metric_key: row.metric_value for row in rows}
