from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Query

from app.api.common import action_rows, actions_by_type
from app.api.dependencies import CurrentUserDep, SessionDep, require_entity
from app.api.routers.helpers import dwell_time_items, task_counts
from app.errors import AnalyticsError, validate_period
from app.infrastructure.core_reader import CoreReader
from app.schemas import API_ERROR_RESPONSES, DwellTimeResponse, ItemResponse, item_response

router = APIRouter(prefix="/boards", tags=["boards"], responses=API_ERROR_RESPONSES)
core = CoreReader()


@router.get("/{boardId}/summary", response_model=ItemResponse)
async def board_summary(
    boardId: int,
    session: SessionDep,
    _: CurrentUserDep,
    period_start: Annotated[date | None, Query()] = None,
    period_end: Annotated[date | None, Query()] = None,
) -> dict[str, Any]:
    validate_period(period_start, period_end)
    await require_entity(session, "boards", boardId)
    actions = await action_rows(
        session, board_id=boardId, period_start=period_start, period_end=period_end
    )
    board = await core.board(session, boardId)
    if board is None:
        raise AnalyticsError(404, "Board not found")
    return item_response(
        {
            "boardId": boardId,
            "projectId": board["project_id"],
            "boardName": board["name"],
            "totalActions": len(actions),
            "actionsByType": actions_by_type(actions),
            "taskLoad": task_counts(actions),
            "periodStart": period_start.isoformat() if period_start else None,
            "periodEnd": period_end.isoformat() if period_end else None,
        }
    )


@router.get("/{boardId}/dwell-time", response_model=DwellTimeResponse)
async def board_dwell_time(
    boardId: int,
    session: SessionDep,
    _: CurrentUserDep,
    period_start: Annotated[date | None, Query()] = None,
    period_end: Annotated[date | None, Query()] = None,
) -> dict[str, Any]:
    validate_period(period_start, period_end)
    await require_entity(session, "boards", boardId)
    return {
        "items": await dwell_time_items(
            session, core, board_ids=[boardId], period_start=period_start, period_end=period_end
        )
    }
