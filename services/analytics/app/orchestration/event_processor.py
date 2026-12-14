import json
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.calculators.dwell_time import DwellTimeCalculator
from app.errors import AnalyticsError
from app.orchestration.rebuild_service import RebuildService

SUPPORTED_ACTIONS = {
    "task.created",
    "task.moved",
    "task.assigned",
    "task.updated",
    "task.deleted",
    "task.restored",
    "comment.added",
    "comment.updated",
    "task.sticker_attached",
    "timer.started",
    "timer.stopped",
    "interval.logged",
    "project.created",
    "project.member_added",
    "project.member_removed",
    "board.created",
    "project.invitation_accepted",
    "company.created",
    "company.member_added",
    "company.member_removed",
    "company.invitation_accepted",
}

_ACTIVITY = frozenset({"summary"})
_TASK_STATE = frozenset({"dwell_time", "task_load", "ktu", "summary"})
EVENT_CALCULATORS: dict[str, frozenset[str]] = {
    "task.created": _TASK_STATE,
    "task.moved": _TASK_STATE,
    "task.assigned": frozenset({"task_load", "ktu", "summary"}),
    "task.updated": frozenset({"ktu", "summary"}),
    "task.deleted": _TASK_STATE,
    "task.restored": _TASK_STATE,
    "comment.added": _ACTIVITY,
    "comment.updated": _ACTIVITY,
    "task.sticker_attached": frozenset({"ktu", "summary"}),
    "timer.started": _ACTIVITY,
    "timer.stopped": _ACTIVITY,
    "interval.logged": _ACTIVITY,
    "project.created": _ACTIVITY,
    "project.member_added": _ACTIVITY,
    "project.member_removed": _ACTIVITY,
    "board.created": _ACTIVITY,
    "project.invitation_accepted": _ACTIVITY,
    "company.created": _ACTIVITY,
    "company.member_added": _ACTIVITY,
    "company.member_removed": _ACTIVITY,
    "company.invitation_accepted": _ACTIVITY,
}


class EventProcessor:
    def __init__(self, rebuild_service: RebuildService | None = None, redis: Any | None = None):
        self.rebuild_service = rebuild_service or RebuildService()
        self.dwell_calculator = DwellTimeCalculator()
        self.redis = redis

    async def process(self, payload: str | dict[str, Any], session: AsyncSession) -> dict[str, Any]:
        if isinstance(payload, str):
            try:
                event = json.loads(payload)
            except json.JSONDecodeError as error:
                raise AnalyticsError(400, "Malformed event JSON") from error
        else:
            event = payload
        if not isinstance(event, dict):
            raise AnalyticsError(400, "Event payload must be a JSON object")

        action_type = event.get("action_type", event.get("event_type"))
        if not isinstance(action_type, str) or not action_type:
            raise AnalyticsError(400, "Event action_type is required")
        if action_type not in SUPPORTED_ACTIONS:
            raise AnalyticsError(400, f"Unsupported analytics event: {action_type}")
        calculators = EVENT_CALCULATORS[action_type]
        event["action_type"] = action_type
        project_id = event.get("project_id")
        if project_id is None and isinstance(event.get("payload"), dict):
            project_id = event["payload"].get("project_id")
        rebuild_kwargs: dict[str, Any] = {"project_id": int(project_id) if project_id else None}
        rebuild_kwargs["calculators"] = calculators
        if self.redis is not None:
            rebuild_kwargs["redis"] = self.redis
        await self.rebuild_service.rebuild(session, **rebuild_kwargs)
        return {"processed": True, "action_type": action_type, "project_id": project_id}
