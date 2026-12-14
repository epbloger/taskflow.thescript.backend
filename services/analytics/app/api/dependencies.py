from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.errors import AnalyticsError
from app.infrastructure.core_reader import CoreReader
from app.infrastructure.db import session_dependency
from app.infrastructure.php_client import PHPClient

bearer_scheme = HTTPBearer(auto_error=False)
core_reader = CoreReader()


@dataclass(frozen=True)
class CurrentUser:
    user_id: int
    claims: dict[str, Any]
    token: str
    is_admin: bool


async def session_context() -> AsyncIterator[AsyncSession]:
    """FastAPI yield dependency that closes the session after the request."""
    async for session in session_dependency():
        yield session


def get_php_client() -> PHPClient:
    return PHPClient()


def token_roles(claims: dict[str, Any]) -> set[str]:
    values: list[Any] = []
    for key in ("role", "roles", "scope", "scopes"):
        value = claims.get(key)
        if isinstance(value, str):
            values.extend(value.replace(",", " ").split())
        elif isinstance(value, list):
            values.extend(value)
    return {str(value).strip().lower() for value in values}


async def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    session: Annotated[AsyncSession, Depends(session_context)],
) -> CurrentUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AnalyticsError(401, "Bearer token is required")

    token = credentials.credentials
    algorithm = settings.jwt_algorithm
    if algorithm.startswith("HS"):
        key = settings.jwt_secret
    else:
        key = settings.jwt_public_key
        if not key and settings.jwt_public_key_path:
            try:
                key = Path(settings.jwt_public_key_path).read_text(encoding="utf-8")
            except OSError as error:
                raise AnalyticsError(503, "JWT public key is not available") from error
    if not key:
        raise AnalyticsError(503, "JWT verification is not configured")

    options: dict[str, Any] = {"verify_aud": bool(settings.jwt_audience)}
    decode_kwargs: dict[str, Any] = {"algorithms": [algorithm], "options": options}
    if settings.jwt_issuer:
        decode_kwargs["issuer"] = settings.jwt_issuer
    if settings.jwt_audience:
        decode_kwargs["audience"] = settings.jwt_audience
    try:
        claims = jwt.decode(token, key, **decode_kwargs)
    except jwt.PyJWTError as error:
        raise AnalyticsError(401, "Invalid or expired bearer token") from error

    raw_user_id = claims.get("sub", claims.get("user_id", claims.get("uid")))
    if not isinstance(raw_user_id, (str, int)):
        raise AnalyticsError(401, "Token does not contain a valid user ID")
    try:
        user_id = int(raw_user_id)
    except (TypeError, ValueError) as error:
        raise AnalyticsError(401, "Token does not contain a valid user ID") from error
    if user_id < 1:
        raise AnalyticsError(401, "Token does not contain a valid user ID")

    try:
        exists = await core_reader.exists(session, "users", user_id)
        if not exists:
            raise AnalyticsError(404, "User not found")
        admin = bool(token_roles(claims) & {"admin", "administrator", "system_admin"})
        if not admin:
            admin = await core_reader.is_admin(session, user_id)
    except SQLAlchemyError:
        raise
    return CurrentUser(user_id=user_id, claims=claims, token=token, is_admin=admin)


async def require_admin(user: Annotated[CurrentUser, Depends(current_user)]) -> CurrentUser:
    if not user.is_admin:
        raise AnalyticsError(403, "Administrator role is required")
    return user


async def require_entity(session: AsyncSession, entity: str, entity_id: int) -> None:
    if not await core_reader.exists(session, entity, entity_id):
        raise AnalyticsError(404, f"{entity.rstrip('s').capitalize()} not found")


SessionDep = Annotated[AsyncSession, Depends(session_context)]
CurrentUserDep = Annotated[CurrentUser, Depends(current_user)]
AdminUserDep = Annotated[CurrentUser, Depends(require_admin)]
PHPClientDep = Annotated[PHPClient, Depends(get_php_client)]
