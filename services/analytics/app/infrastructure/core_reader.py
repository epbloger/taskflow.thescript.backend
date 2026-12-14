import json
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import bindparam, inspect, text
from sqlalchemy.ext.asyncio import AsyncSession


class CoreReader:
    async def table_columns(self, session: AsyncSession, table_name: str) -> set[str]:
        return await session.run_sync(
            lambda sync_session: {
                column["name"]
                for column in inspect(sync_session.connection()).get_columns(table_name)
            }
        )

    async def exists(self, session: AsyncSession, table: str, entity_id: int) -> bool:
        tables = {
            "users": "users",
            "projects": "project",
            "boards": "board",
            "companies": "company",
        }
        table_name = tables.get(table)
        if table_name is None:
            return False
        result = await session.execute(
            text(f"SELECT 1 FROM {table_name} WHERE id = :id LIMIT 1"), {"id": entity_id}
        )
        return result.scalar_one_or_none() is not None

    async def project(self, session: AsyncSession, project_id: int) -> dict[str, Any] | None:
        row = (
            (
                await session.execute(
                    text("SELECT id, name, type, owner_id FROM project WHERE id=:id"),
                    {"id": project_id},
                )
            )
            .mappings()
            .first()
        )
        return dict(row) if row else None

    async def board(self, session: AsyncSession, board_id: int) -> dict[str, Any] | None:
        row = (
            (
                await session.execute(
                    text("SELECT id, project_id, name FROM board WHERE id=:id"), {"id": board_id}
                )
            )
            .mappings()
            .first()
        )
        return dict(row) if row else None

    async def company(self, session: AsyncSession, company_id: int) -> dict[str, Any] | None:
        row = (
            (
                await session.execute(
                    text("SELECT id, name, status FROM company WHERE id=:id"), {"id": company_id}
                )
            )
            .mappings()
            .first()
        )
        return dict(row) if row else None

    async def columns(self, session: AsyncSession, board_id: int) -> list[dict[str, Any]]:
        rows = (
            (
                await session.execute(
                    text(
                        "SELECT id, label, name, is_final, sort_order "
                        "FROM board_columns WHERE board_id=:id ORDER BY sort_order, id"
                    ),
                    {"id": board_id},
                )
            )
            .mappings()
            .all()
        )
        return [dict(row) for row in rows]

    async def boards_for_project(
        self, session: AsyncSession, project_id: int
    ) -> list[dict[str, Any]]:
        rows = (
            (
                await session.execute(
                    text("SELECT id, project_id, name FROM board WHERE project_id=:id ORDER BY id"),
                    {"id": project_id},
                )
            )
            .mappings()
            .all()
        )
        return [dict(row) for row in rows]

    async def project_ids(self, session: AsyncSession) -> list[int]:
        rows: Any = (
            (await session.execute(text("SELECT id FROM project ORDER BY id"))).scalars().all()
        )
        return [int(project_id) for project_id in rows]

    async def company_ids(self, session: AsyncSession) -> list[int]:
        rows: Any = (
            (await session.execute(text("SELECT id FROM company ORDER BY id"))).scalars().all()
        )
        return [int(company_id) for company_id in rows]

    async def first_project_task_date(self, session: AsyncSession, project_id: int) -> date | None:
        value = await session.scalar(
            text("""SELECT DATE(MIN(t.created_at))
                   FROM tasks t JOIN board b ON b.id=t.board_id
                   WHERE b.project_id=:project_id AND t.deleted_at IS NULL"""),
            {"project_id": project_id},
        )
        if value is None:
            return None
        return value.date() if hasattr(value, "date") else date.fromisoformat(str(value))

    async def projects_for_user(self, session: AsyncSession, user_id: int) -> list[dict[str, Any]]:
        rows = (
            (
                await session.execute(
                    text(
                        "SELECT p.id AS project_id, p.name AS project_name, "
                        "COUNT(b.id) AS boards_count FROM project_user pu "
                        "JOIN project p ON p.id=pu.project_id "
                        "LEFT JOIN board b ON b.project_id=p.id "
                        "WHERE pu.user_id=:user_id AND pu.is_left=0 "
                        "GROUP BY p.id, p.name ORDER BY p.id"
                    ),
                    {"user_id": user_id},
                )
            )
            .mappings()
            .all()
        )
        return [dict(row) for row in rows]

    async def companies_for_user(self, session: AsyncSession, user_id: int) -> list[dict[str, Any]]:
        rows = (
            (
                await session.execute(
                    text("""SELECT c.id AS company_id, c.name AS company_name, cm.role
                   FROM company_member cm JOIN company c ON c.id=cm.company_id
                   WHERE cm.user_id=:user_id ORDER BY c.id"""),
                    {"user_id": user_id},
                )
            )
            .mappings()
            .all()
        )
        return [dict(row) for row in rows]

    async def project_members(self, session: AsyncSession, project_id: int) -> list[dict[str, Any]]:
        rows = (
            (
                await session.execute(
                    text(
                        "SELECT user_id, role, joined_at FROM project_user "
                        "WHERE project_id=:project_id AND is_left=0 ORDER BY user_id"
                    ),
                    {"project_id": project_id},
                )
            )
            .mappings()
            .all()
        )
        return [dict(row) for row in rows]

    async def company_members(self, session: AsyncSession, company_id: int) -> list[dict[str, Any]]:
        rows = (
            (
                await session.execute(
                    text(
                        "SELECT user_id, role, joined_at FROM company_member "
                        "WHERE company_id=:company_id ORDER BY user_id"
                    ),
                    {"company_id": company_id},
                )
            )
            .mappings()
            .all()
        )
        return [dict(row) for row in rows]

    async def is_admin(self, session: AsyncSession, user_id: int) -> bool:
        result = await session.execute(
            text(
                "SELECT 1 FROM user_roles ur JOIN roles r ON r.id=ur.role_id "
                "WHERE ur.user_id=:user_id "
                "AND LOWER(r.name) IN ('admin', 'administrator', 'system_admin') LIMIT 1"
            ),
            {"user_id": user_id},
        )
        return result.scalar_one_or_none() is not None

    async def ktu_tasks(
        self, session: AsyncSession, project_id: int, start: date, end: date
    ) -> list[dict[str, Any]]:
        columns = await self.table_columns(session, "tasks")
        weight_columns = [name for name in ("complexity", "difficulty") if name in columns]
        optional_select = ", ".join(f"t.{name}" for name in weight_columns)
        if optional_select:
            optional_select = ", " + optional_select
        query = text(
            "SELECT t.id, t.assigned_to, t.column_id, t.created_at, t.deleted_at, c.is_final"
            + optional_select
            + " FROM tasks t JOIN board b ON b.id=t.board_id"
            + " LEFT JOIN board_columns c ON c.id=t.column_id"
            + " WHERE b.project_id=:project_id AND DATE(t.created_at) BETWEEN :start AND :end"
        )
        rows = (
            (await session.execute(query, {"project_id": project_id, "start": start, "end": end}))
            .mappings()
            .all()
        )
        task_ids = [int(row["id"]) for row in rows]
        sticker_weights: dict[int, Decimal] = {}
        if task_ids:
            sticker_rows = (
                (
                    await session.execute(
                        text("""SELECT m.task_id, s.name, s.data FROM task_sticker_map m
                       JOIN stickers s ON s.id=m.sticker_id
                       WHERE m.task_id IN :task_ids""").bindparams(
                            bindparam("task_ids", expanding=True)
                        ),
                        {"task_ids": task_ids},
                    )
                )
                .mappings()
                .all()
            )
            for sticker in sticker_rows:
                if str(sticker["name"]).strip().casefold() != "sp":
                    continue
                value = self.story_points(sticker["data"])
                if value is not None:
                    task_id = int(sticker["task_id"])
                    sticker_weights[task_id] = sticker_weights.get(task_id, Decimal("0")) + value

        tasks: list[dict[str, Any]] = []
        for row in rows:
            if row["deleted_at"] is not None:
                continue
            weight = sticker_weights.get(int(row["id"]))
            if weight is None:
                for name in weight_columns:
                    weight = self.decimal_value(row.get(name))
                    if weight is not None:
                        break
            tasks.append(
                {
                    "task_id": int(row["id"]),
                    "user_id": int(row["assigned_to"]) if row["assigned_to"] is not None else None,
                    "is_final": bool(row["is_final"]),
                    "weight": weight,
                    "created_at": row["created_at"],
                }
            )
        return tasks

    @staticmethod
    def decimal_value(value: Any) -> Decimal | None:
        if value is None or value == "":
            return None
        try:
            result = Decimal(str(value))
        except (InvalidOperation, ValueError):
            return None
        return result if result > 0 else None

    @classmethod
    def story_points(cls, value: Any) -> Decimal | None:
        if value is None:
            return None
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                return cls.decimal_value(value)
        if isinstance(value, dict):
            for key in ("value", "points", "sp", "story_points"):
                parsed = cls.decimal_value(value.get(key))
                if parsed is not None:
                    return parsed
            return None
        return cls.decimal_value(value)
