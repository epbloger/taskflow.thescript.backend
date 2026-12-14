from datetime import datetime, timedelta

from app.calculators.task_load import TaskLoadCalculator


def test_daily_load_tracks_assignment_final_state_delete_and_restore() -> None:
    start = datetime(2026, 12, 8, 10)
    events = [
        {
            "id": 601,
            "action_type": "task.created",
            "entity_id": 8701,
            "project_id": 770,
            "created_at": start,
            "metadata": {"task_id": 8701, "assigned_to": 510, "is_final": False},
        },
        {
            "id": 602,
            "action_type": "task.assigned",
            "entity_id": 8701,
            "project_id": 770,
            "created_at": start + timedelta(days=1),
            "metadata": {"task_id": 8701, "old_assignee_id": 510, "new_assignee_id": 511},
        },
        {
            "id": 603,
            "action_type": "task.moved",
            "entity_id": 8701,
            "project_id": 770,
            "created_at": start + timedelta(days=2),
            "metadata": {"task_id": 8701, "is_final": True},
        },
        {
            "id": 604,
            "action_type": "task.deleted",
            "entity_id": 8701,
            "project_id": 770,
            "created_at": start + timedelta(days=3),
            "metadata": {"task_id": 8701},
        },
        {
            "id": 605,
            "action_type": "task.restored",
            "entity_id": 8701,
            "project_id": 770,
            "created_at": start + timedelta(days=4),
            "metadata": {"task_id": 8701},
        },
        {
            "id": 606,
            "action_type": "task.moved",
            "entity_id": 8701,
            "project_id": 770,
            "created_at": start + timedelta(days=5),
            "metadata": {"task_id": 8701, "is_final": False},
        },
    ]

    snapshots = TaskLoadCalculator().daily_snapshots(events)

    by_day = {
        (row["date"], row["user_id"]): {
            "total": row["total_tasks"],
            "active": row["active_tasks"],
            "completed": row["completed_tasks"],
        }
        for row in snapshots
    }
    assert by_day[(start.date(), 510)] == {"total": 1, "active": 1, "completed": 0}
    reassigned_day = (start + timedelta(days=1)).date()
    assert by_day[(reassigned_day, 510)] == {
        "total": 0,
        "active": 0,
        "completed": 0,
    }
    assert by_day[(reassigned_day, 511)] == {"total": 1, "active": 1, "completed": 0}
    completed_day = (start + timedelta(days=2)).date()
    assert by_day[(completed_day, 511)] == {
        "total": 1,
        "active": 0,
        "completed": 1,
    }
    assert by_day[((start + timedelta(days=3)).date(), 511)]["total"] == 0
    assert by_day[((start + timedelta(days=4)).date(), 511)]["completed"] == 1
    assert by_day[((start + timedelta(days=5)).date(), 511)]["active"] == 1
