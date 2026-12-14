from fastapi import APIRouter, Request
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.dependencies import SessionDep
from app.errors import AnalyticsError
from app.schemas import API_ERROR_RESPONSES, ItemResponse

router = APIRouter(tags=["health"], responses=API_ERROR_RESPONSES)


@router.get("/health", response_model=ItemResponse)
async def health(request: Request, session: SessionDep) -> dict[str, object]:
    try:
        await session.execute(text("SELECT 1"))
    except SQLAlchemyError as error:
        raise AnalyticsError(503, "MySQL is unavailable") from error

    redis_status = "ok"
    try:
        await request.app.state.redis.ping()
    except Exception:
        redis_status = "unavailable"

    service_status = "healthy" if redis_status == "ok" else "degraded"
    return {"item": {"status": service_status, "database": "ok", "redis": redis_status}}
