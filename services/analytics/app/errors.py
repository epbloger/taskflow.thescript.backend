from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError


class AnalyticsError(Exception):
    def __init__(self, status_code: int, message: str, details: Any | None = None):
        self.status_code = status_code
        self.message = message
        self.details = details


def error_body(status_code: int, message: str, details: Any | None = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": status_code, "message": message}
    if details is not None:
        error["details"] = details
    return {"error": error}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AnalyticsError)
    async def analytics_error_handler(_: Request, exception: AnalyticsError) -> JSONResponse:
        return JSONResponse(
            status_code=exception.status_code,
            content=error_body(exception.status_code, exception.message, exception.details),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _: Request, exception: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=jsonable_encoder(
                error_body(422, "Request validation failed", exception.errors())
            ),
        )

    @app.exception_handler(SQLAlchemyError)
    async def database_error_handler(_: Request, exception: SQLAlchemyError) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content=error_body(503, "MySQL is unavailable"),
        )

    @app.exception_handler(Exception)
    async def unexpected_error_handler(_: Request, exception: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content=error_body(500, "Internal server error"),
        )


def validate_period(period_start: Any, period_end: Any) -> None:
    from datetime import date

    today = date.today()
    if period_start is not None and period_end is not None and period_start > period_end:
        raise AnalyticsError(400, "period_start must be on or before period_end")
    if period_start is not None and period_start > today:
        raise AnalyticsError(400, "period_start cannot be in the future")
    if period_end is not None and period_end > today:
        raise AnalyticsError(400, "period_end cannot be in the future")


def normalized_metadata(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, Mapping):
        return dict(value)
    return None
