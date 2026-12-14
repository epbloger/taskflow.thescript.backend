from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.calculators.dwell_time import DwellTimeCalculator


class SummaryCalculator:
    def calculate(
        self,
        events: list[dict[str, Any]],
        *,
        dwell_intervals: list[dict[str, Any]] | None = None,
        task_load_rows: list[dict[str, Any]] | None = None,
        ktu_rows: list[dict[str, Any]] | None = None,
        project_members: list[dict[str, Any]] | None = None,
        company_members: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        metrics: dict[tuple[str, int], dict[str, Decimal]] = defaultdict(
            lambda: defaultdict(Decimal)
        )
        tasks: dict[int, dict[str, Any]] = {}
        project_users: dict[int, set[int]] = defaultdict(set)
        company_users: dict[int, set[int]] = defaultdict(set)
        company_roles: set[tuple[int, int, str]] = set()
        action_count_by_company_user: dict[tuple[int, int], int] = defaultdict(int)

        for event in events:
            action = str(event.get("action_type", ""))
            actor_id = self.as_int(event.get("user_id"))
            project_id = self.as_int(event.get("project_id"))
            board_id = self.as_int(event.get("board_id"))
            company_id = self.as_int(event.get("company_id"))
            occurred_at = self.as_datetime(event.get("created_at"))
            metadata = DwellTimeCalculator.metadata(event.get("metadata"))

            scopes = [("system", 0)]
            if actor_id:
                scopes.append(("user", actor_id))
            if project_id:
                scopes.append(("project", project_id))
            if board_id:
                scopes.append(("board", board_id))
            if company_id:
                scopes.append(("company", company_id))
            for scope in scopes:
                metrics[scope]["total_actions"] += 1
                metrics[scope][f"action:{action}"] += 1
                if occurred_at is not None:
                    metrics[scope][f"activity_day:{occurred_at:%Y-%m-%d}"] += 1
                    metrics[scope][f"activity_week:{occurred_at:%G-W%V}"] += 1
                    metrics[scope][f"activity_month:{occurred_at:%Y-%m}"] += 1
            if company_id and actor_id:
                action_count_by_company_user[(company_id, actor_id)] += 1

            member_user_id = self.as_int(metadata.get("member_user_id"))
            if action == "project.member_added" and project_id and member_user_id:
                project_users[project_id].add(member_user_id)
            if action == "project.member_removed" and project_id and member_user_id:
                member_id = member_user_id
                project_users[project_id].discard(member_id)
            membership_user_id = self.as_int(metadata.get("user_id"))
            if action == "company.member_added" and company_id and membership_user_id:
                member_id = membership_user_id
                company_users[company_id].add(member_id)
                role = str(metadata.get("role") or "unknown")
                company_roles.add((company_id, member_id, role))
            if action == "company.member_removed" and company_id and membership_user_id:
                member_id = membership_user_id
                company_users[company_id].discard(member_id)

            task_id = self.as_int(metadata.get("task_id", event.get("entity_id")))
            if not task_id or not action.startswith("task."):
                continue
            state = tasks.setdefault(
                task_id,
                {
                    "task_id": task_id,
                    "project_id": project_id,
                    "board_id": board_id,
                    "company_id": company_id,
                    "created_at": None,
                    "completed_at": None,
                    "assignee_id": None,
                    "final": False,
                    "deleted": False,
                },
            )
            for field, value in (
                ("project_id", project_id),
                ("board_id", board_id),
                ("company_id", company_id),
            ):
                if value:
                    state[field] = value
            if action == "task.created":
                state["created_at"] = occurred_at
                state["assignee_id"] = self.as_int(metadata.get("assigned_to"))
                state["final"] = bool(metadata.get("is_final"))
                state["deleted"] = False
            elif action == "task.assigned":
                state["assignee_id"] = self.as_int(
                    metadata.get("new_assignee_id", metadata.get("assigned_to"))
                )
            elif action == "task.moved":
                is_final = bool(metadata.get("is_final"))
                state["final"] = is_final
                state["completed_at"] = occurred_at if is_final else None
            elif action == "task.deleted":
                state["deleted"] = True
            elif action == "task.restored":
                state["deleted"] = False

        for member in project_members or []:
            project_id = self.as_int(member.get("project_id"))
            user_id = self.as_int(member.get("user_id"))
            if project_id and user_id:
                project_users[project_id].add(user_id)
        for member in company_members or []:
            company_id = self.as_int(member.get("company_id"))
            user_id = self.as_int(member.get("user_id"))
            if company_id and user_id:
                company_users[company_id].add(user_id)
                role = str(member.get("role") or "unknown")
                company_roles.add((company_id, user_id, role))

        self.add_task_metrics(metrics, tasks)
        self.add_load_metrics(metrics, task_load_rows or [], company_users)
        self.add_ktu_metrics(metrics, ktu_rows or [])
        self.add_dwell_metrics(metrics, dwell_intervals or [])
        self.add_membership_metrics(metrics, project_users, company_users, company_roles)
        self.add_company_comparison_metrics(metrics, action_count_by_company_user)

        return [
            {
                "scope_type": scope_type,
                "scope_id": scope_id,
                "metric_key": key,
                "metric_value": value,
            }
            for (scope_type, scope_id), values in sorted(metrics.items())
            for key, value in sorted(values.items())
        ]

    @staticmethod
    def add_task_metrics(
        metrics: dict[tuple[str, int], dict[str, Decimal]], tasks: dict[int, dict[str, Any]]
    ) -> None:
        grouped: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
        for task in tasks.values():
            grouped[("system", 0)].append(task)
            for kind, field in (
                ("project", "project_id"),
                ("board", "board_id"),
                ("company", "company_id"),
            ):
                scope_id = task.get(field)
                if scope_id:
                    grouped[(kind, int(scope_id))].append(task)
            assignee_id = task.get("assignee_id")
            if assignee_id:
                grouped[("user", int(assignee_id))].append(task)

        for scope, rows in grouped.items():
            created_count = sum(1 for row in rows if row.get("created_at") is not None)
            active_rows = [row for row in rows if not row["deleted"]]
            completed = [row for row in active_rows if row["final"]]
            deleted = sum(1 for row in rows if row["deleted"])
            metrics[scope]["tasks_total"] = Decimal(len(rows))
            metrics[scope]["tasks_active"] = Decimal(len(active_rows) - len(completed))
            metrics[scope]["tasks_completed"] = Decimal(len(completed))
            metrics[scope]["tasks_deleted"] = Decimal(deleted)
            if scope[0] in {"project", "board"}:
                metrics[scope]["tasks_created"] = Decimal(created_count)
                conversion = (
                    Decimal(len(completed) * 100) / Decimal(created_count)
                    if created_count
                    else Decimal(0)
                )
                metrics[scope]["completion_conversion_percent"] = conversion.quantize(
                    Decimal("0.01")
                )
                lifetimes = [
                    max(0, int((row["completed_at"] - row["created_at"]).total_seconds()))
                    for row in completed
                    if row.get("created_at") is not None and row.get("completed_at") is not None
                ]
                metrics[scope]["average_task_lifetime_seconds"] = (
                    Decimal(sum(lifetimes)) / Decimal(len(lifetimes)) if lifetimes else Decimal(0)
                )

    @staticmethod
    def add_load_metrics(
        metrics: dict[tuple[str, int], dict[str, Decimal]],
        rows: list[dict[str, Any]],
        company_users: dict[int, set[int]],
    ) -> None:
        latest: dict[tuple[int, int], dict[str, Any]] = {}
        for row in rows:
            user_id = int(row["user_id"])
            project_id = SummaryCalculator.as_int(row.get("project_id"))
            if not project_id:
                continue
            key = (user_id, project_id)
            if key not in latest or row["date"] > latest[key]["date"]:
                latest[key] = row

        def add(scope: tuple[str, int], name: str, amount: int) -> None:
            metrics[scope][name] += Decimal(amount)

        for (user_id, project_id), row in latest.items():
            for name, value in (
                ("task_load_total", row["total_tasks"]),
                ("task_load_active", row["active_tasks"]),
                ("task_load_completed", row["completed_tasks"]),
            ):
                add(("user", user_id), name, int(value))
                add(("project", project_id), name, int(value))
                add(("system", 0), name, int(value))
                for company_id, users in company_users.items():
                    if user_id in users:
                        add(("company", company_id), name, int(value))

    @staticmethod
    def add_ktu_metrics(
        metrics: dict[tuple[str, int], dict[str, Decimal]], rows: list[dict[str, Any]]
    ) -> None:
        for row in rows:
            user_id = int(row["user_id"])
            project_id = int(row["project_id"])
            value = Decimal(str(row["ktu_value"]))
            metrics[("user", user_id)][f"ktu_project:{project_id}"] = value
            metrics[("project", project_id)]["ktu_participants"] += Decimal(1)

    @staticmethod
    def add_dwell_metrics(
        metrics: dict[tuple[str, int], dict[str, Decimal]], rows: list[dict[str, Any]]
    ) -> None:
        now = datetime.utcnow()
        values: dict[tuple[str, int, int], list[int]] = defaultdict(list)
        for row in rows:
            seconds = row.get("dwell_seconds")
            if seconds is None and row.get("left_at") is None:
                seconds = max(0, int((now - row["entered_at"]).total_seconds()))
            if seconds is None:
                continue
            column_id = int(row["column_id"])
            values[("system", 0, column_id)].append(int(seconds))
            project_id = int(row.get("project_id") or 0)
            board_id = int(row.get("board_id") or 0)
            if project_id:
                values[("project", project_id, column_id)].append(int(seconds))
            if board_id:
                values[("board", board_id, column_id)].append(int(seconds))
        for (scope_type, scope_id, column_id), seconds in values.items():
            average = Decimal(sum(seconds)) / Decimal(len(seconds))
            metrics[(scope_type, scope_id)][f"dwell_avg_seconds:{column_id}"] = average

    @staticmethod
    def add_membership_metrics(
        metrics: dict[tuple[str, int], dict[str, Decimal]],
        project_users: dict[int, set[int]],
        company_users: dict[int, set[int]],
        company_roles: set[tuple[int, int, str]],
    ) -> None:
        user_projects: dict[int, set[int]] = defaultdict(set)
        user_companies: dict[int, set[int]] = defaultdict(set)
        for project_id, user_ids in project_users.items():
            metrics[("project", project_id)]["member_count"] = Decimal(len(user_ids))
            for user_id in user_ids:
                user_projects[user_id].add(project_id)
        for company_id, user_ids in company_users.items():
            metrics[("company", company_id)]["member_count"] = Decimal(len(user_ids))
            for user_id in user_ids:
                user_companies[user_id].add(company_id)
        for user_id, project_ids in user_projects.items():
            metrics[("user", user_id)]["active_project_count"] = Decimal(len(project_ids))
        for user_id, company_ids in user_companies.items():
            metrics[("user", user_id)]["company_count"] = Decimal(len(company_ids))
        for company_id, user_id, role in company_roles:
            metrics[("user", user_id)][f"company_role:{company_id}:{role}"] = Decimal(1)

    @staticmethod
    def add_company_comparison_metrics(
        metrics: dict[tuple[str, int], dict[str, Decimal]],
        counts: dict[tuple[int, int], int],
    ) -> None:
        for (company_id, user_id), count in counts.items():
            metrics[("company", company_id)][f"member_actions:{user_id}"] = Decimal(count)

    @staticmethod
    def as_int(value: Any) -> int | None:
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def as_datetime(value: Any) -> datetime | None:
        if isinstance(value, datetime):
            return value
        if isinstance(value, date):
            return datetime.combine(value, datetime.min.time())
        if value is None:
            return None
        try:
            return datetime.fromisoformat(str(value))
        except ValueError:
            return None
