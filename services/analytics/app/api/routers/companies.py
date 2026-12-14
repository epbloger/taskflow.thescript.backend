from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Query

from app.api.common import action_rows, actions_by_type
from app.api.dependencies import CurrentUserDep, SessionDep, require_entity
from app.errors import validate_period
from app.infrastructure.core_reader import CoreReader
from app.schemas import (
    API_ERROR_RESPONSES,
    ItemResponse,
    ItemsResponse,
    item_response,
    items_response,
)

router = APIRouter(prefix="/companies", tags=["companies"], responses=API_ERROR_RESPONSES)
core = CoreReader()


@router.get("/{companyId}/summary", response_model=ItemResponse)
async def company_summary(
    companyId: int,
    session: SessionDep,
    _: CurrentUserDep,
    period_start: Annotated[date | None, Query()] = None,
    period_end: Annotated[date | None, Query()] = None,
) -> dict[str, Any]:
    validate_period(period_start, period_end)
    await require_entity(session, "companies", companyId)
    actions = await action_rows(
        session, company_id=companyId, period_start=period_start, period_end=period_end
    )
    company = await core.company(session, companyId)
    members = await core.company_members(session, companyId)
    return item_response(
        {
            "companyId": companyId,
            "companyName": company.get("name") if company else None,
            "totalActions": len(actions),
            "actionsByType": actions_by_type(actions),
            "memberCount": len(members),
            "periodStart": period_start.isoformat() if period_start else None,
            "periodEnd": period_end.isoformat() if period_end else None,
        }
    )


@router.get("/{companyId}/members", response_model=ItemsResponse)
async def company_members(
    companyId: int,
    session: SessionDep,
    _: CurrentUserDep,
    period_start: Annotated[date | None, Query()] = None,
    period_end: Annotated[date | None, Query()] = None,
) -> dict[str, Any]:
    validate_period(period_start, period_end)
    await require_entity(session, "companies", companyId)
    members = await core.company_members(session, companyId)
    actions = await action_rows(
        session, company_id=companyId, period_start=period_start, period_end=period_end
    )
    counts: dict[int, int] = {}
    for action in actions:
        counts[action.user_id] = counts.get(action.user_id, 0) + 1
    rows = [
        {
            "userId": int(member["user_id"]),
            "role": member["role"],
            "totalActions": counts.get(int(member["user_id"]), 0),
        }
        for member in members
    ]
    return items_response(rows)
