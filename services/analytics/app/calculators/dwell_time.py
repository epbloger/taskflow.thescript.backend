from datetime import datetime
from typing import Any


class DwellTimeCalculator:
    def build_intervals(self, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
        intervals: list[dict[str, Any]] = []
        current: dict[int, dict[str, Any]] = {}
        ordered = sorted(events, key=lambda event: (event["created_at"], int(event.get("id", 0))))

        for event in ordered:
            action = event.get("action_type")
            metadata = self.metadata(event.get("metadata"))
            task_id = int(metadata.get("task_id", event.get("entity_id", 0)) or 0)
            occurred_at = self.as_datetime(event["created_at"])
            if task_id < 1:
                continue

            if action == "task.created":
                column_id = self.as_int(metadata.get("column_id"))
                self.open_interval(current, intervals, task_id, column_id, event, occurred_at)
            elif action == "task.moved":
                closed = self.close_interval(current, task_id, occurred_at)
                if closed is not None:
                    intervals.append(closed)
                column_id = self.as_int(metadata.get("new_column_id"))
                self.open_interval(current, intervals, task_id, column_id, event, occurred_at)
            elif action == "task.deleted":
                closed = self.close_interval(current, task_id, occurred_at)
                if closed is not None:
                    intervals.append(closed)
            elif action == "task.restored":
                column_id = self.as_int(metadata.get("column_id"))
                self.open_interval(current, intervals, task_id, column_id, event, occurred_at)

        intervals.extend(current.values())
        return intervals

    @staticmethod
    def close_interval(
        current: dict[int, dict[str, Any]], task_id: int, left_at: datetime
    ) -> dict[str, Any] | None:
        interval = current.pop(task_id, None)
        if interval is None:
            return None
        seconds = max(0, int((left_at - interval["entered_at"]).total_seconds()))
        interval["left_at"] = left_at
        interval["dwell_seconds"] = seconds
        return interval

    @staticmethod
    def open_interval(
        current: dict[int, dict[str, Any]],
        intervals: list[dict[str, Any]],
        task_id: int,
        column_id: int | None,
        event: dict[str, Any],
        entered_at: datetime,
    ) -> None:
        if column_id is None or column_id < 1:
            return
        if task_id in current:
            return
        current[task_id] = {
            "task_id": task_id,
            "column_id": column_id,
            "project_id": int(event.get("project_id") or 0),
            "board_id": int(event.get("board_id") or 0),
            "entered_at": entered_at,
            "left_at": None,
            "dwell_seconds": None,
            "user_id": int(event.get("user_id") or 0),
        }

    @staticmethod
    def metadata(value: Any) -> dict[str, Any]:
        if isinstance(value, dict):
            return value
        if isinstance(value, str):
            import json

            try:
                parsed = json.loads(value)
            except json.JSONDecodeError:
                return {}
            return parsed if isinstance(parsed, dict) else {}
        return {}

    @staticmethod
    def as_int(value: Any) -> int | None:
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def as_datetime(value: Any) -> datetime:
        return value if isinstance(value, datetime) else datetime.fromisoformat(str(value))


def human_duration(seconds: int | None, *, is_final: bool = False) -> str:
    if is_final:
        return "final"
    if seconds is None:
        return "0 seconds"
    days, remainder = divmod(max(seconds, 0), 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, secs = divmod(remainder, 60)
    parts: list[str] = []
    for value, singular in ((days, "day"), (hours, "hour"), (minutes, "minute"), (secs, "second")):
        if value:
            parts.append(f"{value} {singular if value == 1 else singular + 's'}")
        if len(parts) == 2:
            break
    return " ".join(parts) or "0 seconds"
