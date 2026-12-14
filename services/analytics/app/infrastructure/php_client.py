import asyncio
from typing import Any

import httpx

from app.config import settings


class PHPClientError(Exception):
    pass


class PHPClient:
    def __init__(
        self, base_url: str | None = None, timeout: float | None = None, attempts: int = 3
    ):
        self.base_url = (base_url or settings.php_api_url).rstrip("/")
        self.timeout = timeout or settings.request_timeout_seconds
        self.attempts = max(1, attempts)

    async def get(self, path: str, token: str) -> dict[str, Any] | list[Any] | None:
        headers = {"Authorization": f"Bearer {token}"}
        for attempt in range(self.attempts):
            try:
                async with httpx.AsyncClient(
                    base_url=self.base_url, timeout=self.timeout
                ) as client:
                    response = await client.get(path, headers=headers)
                if response.status_code == 404:
                    return None
                if response.status_code >= 500:
                    if attempt + 1 < self.attempts:
                        await asyncio.sleep(0.1 * (2**attempt))
                        continue
                    raise PHPClientError(f"PHP API returned {response.status_code}")
                response.raise_for_status()
                data: Any = response.json()
                if isinstance(data, dict) and "item" in data:
                    result = data["item"]
                    if isinstance(result, (dict, list)):
                        return result
                    raise PHPClientError("PHP API returned an invalid item DTO")
                if isinstance(data, dict) and "items" in data:
                    result = data["items"]
                    if isinstance(result, list):
                        return result
                    raise PHPClientError("PHP API returned an invalid items DTO")
                if isinstance(data, (dict, list)):
                    return data
                raise PHPClientError("PHP API returned an unsupported response")
            except (httpx.TimeoutException, httpx.ConnectError) as error:
                if attempt + 1 == self.attempts:
                    raise PHPClientError("PHP API request timed out or is unavailable") from error
                await asyncio.sleep(0.1 * (2**attempt))
            except httpx.HTTPStatusError as error:
                raise PHPClientError(f"PHP API returned {error.response.status_code}") from error
        raise PHPClientError("PHP API request failed")

    async def project(self, project_id: int, token: str) -> dict[str, Any] | None:
        return await self.get(f"/project/{project_id}", token)  # type: ignore[return-value]

    async def board(self, board_id: int, token: str) -> dict[str, Any] | None:
        return await self.get(f"/board/{board_id}", token)  # type: ignore[return-value]

    async def task(self, task_id: int, token: str) -> dict[str, Any] | None:
        return await self.get(f"/task/{task_id}", token)  # type: ignore[return-value]

    async def sticker(self, sticker_id: int, token: str) -> dict[str, Any] | None:
        return await self.get(f"/sticker/{sticker_id}", token)  # type: ignore[return-value]

    async def columns(self, board_id: int, token: str) -> list[dict[str, Any]] | None:
        return await self.get(f"/board/{board_id}/column", token)  # type: ignore[return-value]

    async def project_members(self, project_id: int, token: str) -> list[dict[str, Any]] | None:
        return await self.get(f"/project/{project_id}/member", token)  # type: ignore[return-value]

    async def company_members(self, company_id: int, token: str) -> list[dict[str, Any]] | None:
        return await self.get(f"/company/{company_id}/member", token)  # type: ignore[return-value]
