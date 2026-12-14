import logging
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, status

from app.api.dependencies import AdminUserDep
from app.errors import validate_period
from app.infrastructure.db import SessionFactory
from app.infrastructure.redis_client import create_redis
from app.orchestration.rebuild_service import RebuildService
from app.schemas import API_ERROR_RESPONSES, RebuildAccepted, RebuildRequest

logger = logging.getLogger("analytics.admin")
router = APIRouter(tags=["admin"], responses=API_ERROR_RESPONSES)


async def run_rebuild(job_id: str, request: RebuildRequest) -> None:
    redis = create_redis()
    try:
        async with SessionFactory() as session:
            result = await RebuildService().rebuild(
                session,
                project_id=request.project_id,
                period_start=request.period_start,
                period_end=request.period_end,
                redis=redis,
            )
        logger.info("Analytics rebuild %s completed: %s", job_id, result)
    except Exception:
        logger.exception("Analytics rebuild %s failed", job_id)
    finally:
        await redis.aclose()  # type: ignore[attr-defined]


@router.post("/rebuild", status_code=status.HTTP_202_ACCEPTED, response_model=RebuildAccepted)
async def rebuild_analytics(
    request: RebuildRequest,
    background_tasks: BackgroundTasks,
    _: AdminUserDep,
) -> dict[str, Any]:
    validate_period(request.period_start, request.period_end)
    job_id = str(uuid4())
    background_tasks.add_task(run_rebuild, job_id, request)
    return {"item": {"jobId": job_id, "status": "accepted"}}
