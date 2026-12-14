from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.common import period_filter
from app.calculators.dwell_time import human_duration
from app.infrastructure.core_reader import CoreReader
from app.infrastructure.models import ActionLog, TaskDwellTime, UserTaskLoad


async def user_task_load(
    session: AsyncSession,
    user_id: int,
    period_start: date | None,
    period_end: date | None,
) -> dict[str, int]:
    filters = [
        UserTaskLoad.user_id == user_id,
        *period_filter(UserTaskLoad.date, period_start, period_end),
    ]
    rows = (
        await session.scalars(
            select(UserTaskLoad)
            .where(*filters)
            .order_by(UserTaskLoad.date.desc(), UserTaskLoad.project_id)
        )
    ).all()
    latest: dict[int | None, UserTaskLoad] = {}
    for row in rows:
        latest.setdefault(row.project_id, row)
    return {
        "total": sum(row.total_tasks for row in latest.values()),
        "active": sum(row.active_tasks for row in latest.values()),
        "completed": sum(row.completed_tasks for row in latest.values()),
    }


def task_counts(actions: list[ActionLog]) -> dict[str, int]:
    tasks: dict[int, dict[str, bool]] = {}
    for action in actions:
        metadata = action.metadata_json or {}
        try:
            task_id = int(str(metadata.get("task_id", action.entity_id)))
        except (TypeError, ValueError):
            continue
        if action.action_type == "task.created":
            tasks[task_id] = {"final": bool(metadata.get("is_final")), "deleted": False}
        elif task_id in tasks and action.action_type == "task.moved":
            tasks[task_id]["final"] = bool(metadata.get("is_final"))
        elif task_id in tasks and action.action_type == "task.deleted":
            tasks[task_id]["deleted"] = True
        elif task_id in tasks and action.action_type == "task.restored":
            tasks[task_id]["deleted"] = False
    completed = sum(1 for state in tasks.values() if state["final"] and not state["deleted"])
    total = sum(1 for state in tasks.values() if not state["deleted"])
    return {"total": total, "active": total - completed, "completed": completed}


async def dwell_time_items(
    session: AsyncSession,
    core: CoreReader,
    *,
    board_ids: list[int],
    period_start: date | None,
    period_end: date | None,
) -> list[dict[str, Any]]:
    columns: list[dict[str, Any]] = []
    for board_id in board_ids:
        columns.extend(await core.columns(session, board_id))
    if not columns:
        return []

    filters: list[Any] = [TaskDwellTime.board_id.in_(board_ids)]
    if period_start is not None:
        period_start_at = datetime.combine(period_start, time.min)
        filters.append(
            (TaskDwellTime.left_at.is_(None)) | (TaskDwellTime.left_at >= period_start_at)
        )
    if period_end is not None:
        next_day_at = datetime.combine(period_end + timedelta(days=1), time.min)
        filters.append(TaskDwellTime.entered_at < next_day_at)
    records = (await session.scalars(select(TaskDwellTime).where(*filters))).all()
    by_column: dict[int, list[TaskDwellTime]] = defaultdict(list)
    for record in records:
        by_column[record.column_id].append(record)

    output: list[dict[str, Any]] = []
    now = datetime.utcnow()
    for column in columns:
        column_id = int(column["id"])
        rows = by_column.get(column_id, [])
        is_final = bool(column["is_final"])
        seconds: list[int] = []
        if not is_final:
            for row in rows:
                value = row.dwell_seconds
                if value is None and row.left_at is None:
                    value = max(0, int((now - row.entered_at).total_seconds()))
                if value is not None:
                    seconds.append(int(value))
        average = round(sum(seconds) / len(seconds)) if seconds else None
        output.append(
            {
                "columnId": column_id,
                "columnName": str(column["label"] or column["name"]),
                "avgDwellSeconds": None if is_final else average,
                "avgDwellHuman": human_duration(average, is_final=is_final),
                "taskCount": len({row.task_id for row in rows}),
            }
        )
    return output
