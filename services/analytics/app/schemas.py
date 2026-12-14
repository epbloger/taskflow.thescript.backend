from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ErrorDto(BaseModel):
    code: int
    message: str
    details: Any | None = None


class ErrorResponse(BaseModel):
    error: ErrorDto


API_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    status: {"model": ErrorResponse} for status in (400, 401, 403, 404, 422, 500, 503)
}


class ItemResponse(BaseModel):
    item: dict[str, Any]


class ItemsMeta(BaseModel):
    page: int | None = None
    perPage: int | None = None
    total: int | None = None


class ItemsResponse(BaseModel):
    items: list[dict[str, Any]]
    meta: ItemsMeta | None = None


class DwellTimeItem(BaseModel):
    columnId: int
    columnName: str
    avgDwellSeconds: int | None
    avgDwellHuman: str
    taskCount: int


class DwellTimeResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    items: list[DwellTimeItem]


class RebuildRequest(BaseModel):
    project_id: int | None = Field(default=None, gt=0)
    period_start: date | None = None
    period_end: date | None = None


class RebuildAccepted(BaseModel):
    item: dict[str, Any]


class ActionDto(BaseModel):
    id: int
    userId: int
    actionType: str
    entityType: str
    entityId: int
    projectId: int | None
    boardId: int | None
    companyId: int | None
    metadata: dict[str, Any] | None
    createdAt: datetime


class PeriodQuery(BaseModel):
    period_start: date | None = None
    period_end: date | None = None


def items_response(
    items: list[dict[str, Any]],
    *,
    page: int | None = None,
    per_page: int | None = None,
    total: int | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {"items": items}
    if page is not None and per_page is not None:
        result["meta"] = {"page": page, "perPage": per_page, "total": total or 0}
    return result


def item_response(item: dict[str, Any]) -> dict[str, Any]:
    return {"item": item}
