from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.api.common import (
    action_dict,
    action_rows,
    actions_by_type,
    ktu_period_overlap_filter,
    period_filter,
)
from app.api.dependencies import CurrentUserDep, SessionDep, require_entity
from app.api.routers.helpers import user_task_load
from app.errors import validate_period
from app.infrastructure.core_reader import CoreReader
from app.infrastructure.models import ActionLog, KtuRecord, UserTaskLoad
from app.schemas import (
    API_ERROR_RESPONSES,
    ItemResponse,
    ItemsResponse,
    item_response,
    items_response,
)

router = APIRouter(prefix="/users", tags=["users"], responses=API_ERROR_RESPONSES)
core = CoreReader()


@router.get("/{userId}/summary", response_model=ItemResponse)
async def user_summary(
    userId: int,
    session: SessionDep,
    _: CurrentUserDep,
    period_start: Annotated[date | None, Query()] = None,
    period_end: Annotated[date | None, Query()] = None,
) -> dict[str, Any]:
    validate_period(period_start, period_end)
    await require_entity(session, "users", userId)
    actions = await action_rows(
        session, user_id=userId, period_start=period_start, period_end=period_end
    )
    load = await user_task_load(session, userId, period_start, period_end)
    projects = await core.projects_for_user(session, userId)
    companies = await core.companies_for_user(session, userId)
    ktu_filters = [
        KtuRecord.user_id == userId,
        *ktu_period_overlap_filter(
            KtuRecord.period_start, KtuRecord.period_end, period_start, period_end
        ),
    ]
    ktu_rows = (
        await session.scalars(select(KtuRecord).where(*ktu_filters).order_by(KtuRecord.project_id))
    ).all()
    ktu_summary = []
    for row in ktu_rows:
        project = await core.project(session, row.project_id)
        ktu_summary.append(
            {
                "projectId": row.project_id,
                "projectName": project.get("name") if project else None,
                "ktu": float(row.ktu_value),
            }
        )
    return item_response(
        {
            "userId": userId,
            "totalActions": len(actions),
            "actionsByType": actions_by_type(actions),
            "taskLoad": load,
            "activeProjects": len(projects),
            "companies": len(companies),
            "ktuSummary": ktu_summary,
            "periodStart": period_start.isoformat() if period_start else None,
            "periodEnd": period_end.isoformat() if period_end else None,
        }
    )


@router.get("/{userId}/actions", response_model=ItemsResponse)
async def user_actions(
    userId: int,
    session: SessionDep,
    _: CurrentUserDep,
    period_start: Annotated[date | None, Query()] = None,
    period_end: Annotated[date | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    perPage: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, Any]:
    validate_period(period_start, period_end)
    await require_entity(session, "users", userId)
    filters = [
        ActionLog.user_id == userId,
        *period_filter(ActionLog.created_at, period_start, period_end),
    ]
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


@router.get("/{userId}/task-load", response_model=ItemsResponse)
async def user_load(
    userId: int,
    session: SessionDep,
    _: CurrentUserDep,
    period_start: Annotated[date | None, Query()] = None,
    period_end: Annotated[date | None, Query()] = None,
) -> dict[str, Any]:
    validate_period(period_start, period_end)
    await require_entity(session, "users", userId)
    filters = [
        UserTaskLoad.user_id == userId,
        *period_filter(UserTaskLoad.date, period_start, period_end),
    ]
    rows = (
        await session.scalars(
            select(UserTaskLoad)
            .where(*filters)
            .order_by(UserTaskLoad.date, UserTaskLoad.project_id)
        )
    ).all()
    return items_response(
        [
            {
                "userId": row.user_id,
                "projectId": row.project_id,
                "date": row.date.isoformat(),
                "total": row.total_tasks,
                "active": row.active_tasks,
                "completed": row.completed_tasks,
            }
            for row in rows
        ]
    )


@router.get("/{userId}/projects", response_model=ItemResponse)
async def user_projects(
    userId: int,
    session: SessionDep,
    _: CurrentUserDep,
    period_start: Annotated[date | None, Query()] = None,
    period_end: Annotated[date | None, Query()] = None,
) -> dict[str, Any]:
    validate_period(period_start, period_end)
    await require_entity(session, "users", userId)
    projects = await core.projects_for_user(session, userId)
    return item_response(
        {
            "userId": userId,
            "projectCount": len(projects),
            "boardCount": sum(int(project["boards_count"] or 0) for project in projects),
            "projects": [
                {
                    "projectId": row["project_id"],
                    "projectName": row["project_name"],
                    "boardCount": int(row["boards_count"] or 0),
                }
                for row in projects
            ],
            "periodStart": period_start.isoformat() if period_start else None,
            "periodEnd": period_end.isoformat() if period_end else None,
        }
    )


@router.get("/{userId}/companies", response_model=ItemResponse)
async def user_companies(
    userId: int,
    session: SessionDep,
    _: CurrentUserDep,
    period_start: Annotated[date | None, Query()] = None,
    period_end: Annotated[date | None, Query()] = None,
) -> dict[str, Any]:
    validate_period(period_start, period_end)
    await require_entity(session, "users", userId)
    companies = await core.companies_for_user(session, userId)
    return item_response(
        {
            "userId": userId,
            "companyCount": len(companies),
            "companies": [
                {
                    "companyId": row["company_id"],
                    "companyName": row["company_name"],
                    "role": row["role"],
                }
                for row in companies
            ],
            "periodStart": period_start.isoformat() if period_start else None,
            "periodEnd": period_end.isoformat() if period_end else None,
        }
    )
