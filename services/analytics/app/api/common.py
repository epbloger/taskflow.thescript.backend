from datetime import date, datetime, time
from typing import Any

from sqlalchemy import DateTime, and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.calculators.dwell_time import DwellTimeCalculator
from app.errors import validate_period
from app.infrastructure.models import ActionLog


def period_filter(column: Any, period_start: date | None, period_end: date | None) -> list[Any]:
    validate_period(period_start, period_end)
    filters: list[Any] = []
    if period_start is not None:
        filters.append(column >= period_start)
    if period_end is not None:
        value = (
            datetime.combine(period_end, time.max)
            if isinstance(column.type, DateTime)
            else period_end
        )
        filters.append(column <= value)
    return filters


def period_overlap_filter(
    column_start: Any, column_end: Any, period_start: date | None, period_end: date | None
) -> list[Any]:
    validate_period(period_start, period_end)
    filters: list[Any] = []
    if period_start is not None:
        filters.append(column_end >= period_start)
    if period_end is not None:
        filters.append(column_start <= period_end)
    return filters


def current_month_bounds() -> tuple[date, date]:
    today = date.today()
    return today.replace(day=1), today


def ktu_period_overlap_filter(
    column_start: Any,
    column_end: Any,
    period_start: date | None,
    period_end: date | None,
) -> list[Any]:
    if period_start is None and period_end is None:
        period_start, period_end = current_month_bounds()
    return period_overlap_filter(column_start, column_end, period_start, period_end)


async def action_rows(
    session: AsyncSession,
    *,
    user_id: int | None = None,
    project_id: int | None = None,
    board_id: int | None = None,
    company_id: int | None = None,
    period_start: date | None = None,
    period_end: date | None = None,
) -> list[ActionLog]:
    filters: list[Any] = []
    if user_id is not None:
        filters.append(ActionLog.user_id == user_id)
    if project_id is not None:
        filters.append(ActionLog.project_id == project_id)
    if board_id is not None:
        filters.append(ActionLog.board_id == board_id)
    if company_id is not None:
        filters.append(ActionLog.company_id == company_id)
    filters.extend(period_filter(ActionLog.created_at, period_start, period_end))
    query = select(ActionLog).where(and_(*filters)).order_by(ActionLog.created_at, ActionLog.id)
    return list((await session.scalars(query)).all())


def action_dict(action: ActionLog) -> dict[str, Any]:
    return {
        "id": action.id,
        "userId": action.user_id,
        "actionType": action.action_type,
        "entityType": action.entity_type,
        "entityId": action.entity_id,
        "projectId": action.project_id,
        "boardId": action.board_id,
        "companyId": action.company_id,
        "metadata": DwellTimeCalculator.metadata(action.metadata_json),
        "createdAt": action.created_at.isoformat(),
    }


def actions_by_type(actions: list[ActionLog]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for action in actions:
        counts[action.action_type] = counts.get(action.action_type, 0) + 1
    return dict(sorted(counts.items()))
