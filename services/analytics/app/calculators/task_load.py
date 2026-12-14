from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from app.calculators.dwell_time import DwellTimeCalculator


class TaskLoadCalculator:
    def daily_snapshots(self, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
        states: dict[int, dict[str, Any]] = {}
        users_by_project: dict[int, set[int]] = defaultdict(set)
        events_by_day: dict[date, list[dict[str, Any]]] = defaultdict(list)
        ordered = sorted(events, key=lambda event: (event["created_at"], int(event.get("id", 0))))
        for event in ordered:
            events_by_day[self.as_date(event["created_at"])].append(event)

        if not events_by_day:
            return []

        snapshots: list[dict[str, Any]] = []
        day = min(events_by_day)
        last_day = max(max(events_by_day), date.today())
        while day <= last_day:
            for event in events_by_day.get(day, []):
                action = event.get("action_type")
                metadata = DwellTimeCalculator.metadata(event.get("metadata"))
                task_id = int(metadata.get("task_id", event.get("entity_id", 0)) or 0)
                if task_id < 1:
                    continue
                project_id = int(event.get("project_id") or 0)
                if project_id < 1:
                    continue
                state = states.get(task_id)

                if action == "task.created":
                    assigned_to = metadata.get("assigned_to")
                    user_id = int(assigned_to) if assigned_to is not None else None
                    states[task_id] = {
                        "user_id": user_id,
                        "project_id": project_id,
                        "is_final": bool(metadata.get("is_final")),
                        "deleted": False,
                    }
                    if user_id is not None and project_id > 0:
                        users_by_project[project_id].add(user_id)
                    continue

                if state is None:
                    continue
                if action == "task.assigned":
                    assignee = metadata.get("new_assignee_id", metadata.get("assigned_to"))
                    user_id = int(assignee) if assignee is not None else None
                    state["user_id"] = user_id
                    if user_id is not None:
                        users_by_project[int(state["project_id"])].add(user_id)
                elif action == "task.moved":
                    state["is_final"] = bool(metadata.get("is_final"))
                elif action == "task.deleted":
                    state["deleted"] = True
                elif action == "task.restored":
                    state["deleted"] = False

            project_ids = {
                int(state["project_id"])
                for state in states.values()
                if int(state["project_id"]) > 0
            }
            for project_id in project_ids:
                for user_id in users_by_project[project_id]:
                    counts = self.counts(states, user_id, project_id)
                    snapshots.append(
                        {"user_id": user_id, "project_id": project_id, "date": day, **counts}
                    )
            day += timedelta(days=1)

        return snapshots

    @staticmethod
    def counts(states: dict[int, dict[str, Any]], user_id: int, project_id: int) -> dict[str, int]:
        assigned = [
            state
            for state in states.values()
            if state["user_id"] == user_id
            and state["project_id"] == project_id
            and not state["deleted"]
        ]
        completed = sum(1 for state in assigned if state["is_final"])
        return {
            "total_tasks": len(assigned),
            "active_tasks": len(assigned) - completed,
            "completed_tasks": completed,
        }

    @staticmethod
    def as_date(value: Any) -> date:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        return datetime.fromisoformat(str(value)).date()
