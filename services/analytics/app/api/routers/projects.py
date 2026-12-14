from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.common import action_rows, actions_by_type, ktu_period_overlap_filter
from app.api.dependencies import CurrentUserDep, SessionDep, require_entity
from app.api.routers.helpers import dwell_time_items, task_counts
from app.errors import validate_period
from app.infrastructure.core_reader import CoreReader
from app.infrastructure.models import KtuRecord
from app.schemas import (
    API_ERROR_RESPONSES,
    DwellTimeResponse,
    ItemResponse,
    ItemsResponse,
    item_response,
)

router = APIRouter(prefix="/projects", tags=["projects"], responses=API_ERROR_RESPONSES)
core = CoreReader()


@router.get("/{projectId}/summary", response_model=ItemResponse)
async def project_summary(
    projectId: int,
    session: SessionDep,
    _: CurrentUserDep,
    period_start: Annotated[date | None, Query()] = None,
    period_end: Annotated[date | None, Query()] = None,
) -> dict[str, Any]:
    validate_period(period_start, period_end)
    await require_entity(session, "projects", projectId)
    actions = await action_rows(
        session, project_id=projectId, period_start=period_start, period_end=period_end
    )
    project = await core.project(session, projectId)
    return item_response(
        {
            "projectId": projectId,
            "projectName": project.get("name") if project else None,
            "totalActions": len(actions),
            "actionsByType": actions_by_type(actions),
            "taskLoad": task_counts(actions),
            "periodStart": period_start.isoformat() if period_start else None,
            "periodEnd": period_end.isoformat() if period_end else None,
        }
    )


@router.get("/{projectId}/dwell-time", response_model=DwellTimeResponse)
async def project_dwell_time(
    projectId: int,
    session: SessionDep,
    _: CurrentUserDep,
    period_start: Annotated[date | None, Query()] = None,
    period_end: Annotated[date | None, Query()] = None,
) -> dict[str, Any]:
    validate_period(period_start, period_end)
    await require_entity(session, "projects", projectId)
    boards = await core.boards_for_project(session, projectId)
    board_ids = [int(board["id"]) for board in boards]
    return {
        "items": await dwell_time_items(
            session, core, board_ids=board_ids, period_start=period_start, period_end=period_end
        )
    }


@router.get("/{projectId}/ktu", response_model=ItemsResponse)
async def project_ktu(
    projectId: int,
    session: SessionDep,
    _: CurrentUserDep,
    period_start: Annotated[date | None, Query()] = None,
    period_end: Annotated[date | None, Query()] = None,
) -> dict[str, Any]:
    validate_period(period_start, period_end)
    await require_entity(session, "projects", projectId)
    filters = [
        KtuRecord.project_id == projectId,
        *ktu_period_overlap_filter(
            KtuRecord.period_start, KtuRecord.period_end, period_start, period_end
        ),
    ]
    rows = (
        await session.scalars(select(KtuRecord).where(*filters).order_by(KtuRecord.user_id))
    ).all()
    return {
        "items": [
            {
                "userId": row.user_id,
                "projectId": row.project_id,
                "userSpSum": float(row.user_sp_sum),
                "totalSpSum": float(row.total_sp_sum),
                "ktu": float(row.ktu_value),
                "periodStart": row.period_start.isoformat(),
                "periodEnd": row.period_end.isoformat(),
            }
            for row in rows
        ]
    }
