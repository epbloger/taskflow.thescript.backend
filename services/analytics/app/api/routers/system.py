from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.api.common import action_dict, period_filter
from app.api.dependencies import AdminUserDep, SessionDep
from app.errors import validate_period
from app.infrastructure.models import ActionLog
from app.schemas import (
    API_ERROR_RESPONSES,
    ItemResponse,
    ItemsResponse,
    item_response,
    items_response,
)

router = APIRouter(prefix="/system", tags=["system"], responses=API_ERROR_RESPONSES)


@router.get("/summary", response_model=ItemResponse)
async def system_summary(
    session: SessionDep,
    _: AdminUserDep,
    period_start: Annotated[date | None, Query()] = None,
    period_end: Annotated[date | None, Query()] = None,
) -> dict[str, Any]:
    validate_period(period_start, period_end)
    filters = period_filter(ActionLog.created_at, period_start, period_end)
    total = int(
        await session.scalar(select(func.count()).select_from(ActionLog).where(*filters)) or 0
    )
    users = int(
        await session.scalar(select(func.count(func.distinct(ActionLog.user_id))).where(*filters))
        or 0
    )
    types = (
        await session.execute(
            select(ActionLog.action_type, func.count())
            .where(*filters)
            .group_by(ActionLog.action_type)
            .order_by(ActionLog.action_type)
        )
    ).all()
    return item_response(
        {
            "totalActions": total,
            "activeUsers": users,
            "actionsByType": {action_type: int(count) for action_type, count in types},
            "periodStart": period_start.isoformat() if period_start else None,
            "periodEnd": period_end.isoformat() if period_end else None,
        }
    )


@router.get("/actions", response_model=ItemsResponse)
async def system_actions(
    session: SessionDep,
    _: AdminUserDep,
    period_start: Annotated[date | None, Query()] = None,
    period_end: Annotated[date | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    perPage: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, Any]:
    validate_period(period_start, period_end)
    filters = period_filter(ActionLog.created_at, period_start, period_end)
    total = int(
        await session.scalar(select(func.count()).select_from(ActionLog).where(*filters)) or 0
    )
    rows = (
        await session.scalars(
            select(ActionLog)
            .where(*filters)
            .order_by(ActionLog.created_at.desc(), ActionLog.id.desc())
            .offset((page - 1) * perPage)
            .limit(perPage)
        )
    ).all()
    return items_response(
        [action_dict(row) for row in rows], page=page, per_page=perPage, total=total
    )
