from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.common import ktu_period_overlap_filter
from app.api.dependencies import CurrentUserDep, SessionDep, require_entity
from app.errors import validate_period
from app.infrastructure.models import KtuRecord
from app.schemas import API_ERROR_RESPONSES, ItemsResponse, items_response

router = APIRouter(prefix="/ktu", tags=["ktu"], responses=API_ERROR_RESPONSES)


@router.get("/projects/{projectId}", response_model=ItemsResponse)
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
        await session.scalars(
            select(KtuRecord).where(*filters).order_by(KtuRecord.period_start, KtuRecord.user_id)
        )
    ).all()
    return items_response(
        [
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
    )


@router.get("/users/{userId}", response_model=ItemsResponse)
async def user_ktu(
    userId: int,
    session: SessionDep,
    _: CurrentUserDep,
    period_start: Annotated[date | None, Query()] = None,
    period_end: Annotated[date | None, Query()] = None,
) -> dict[str, Any]:
    validate_period(period_start, period_end)
    await require_entity(session, "users", userId)
    filters = [
        KtuRecord.user_id == userId,
        *ktu_period_overlap_filter(
            KtuRecord.period_start, KtuRecord.period_end, period_start, period_end
        ),
    ]
    rows = (
        await session.scalars(
            select(KtuRecord).where(*filters).order_by(KtuRecord.period_start, KtuRecord.project_id)
        )
    ).all()
    return items_response(
        [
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
    )
