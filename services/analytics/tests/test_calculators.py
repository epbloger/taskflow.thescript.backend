from datetime import datetime, timedelta
from decimal import Decimal

from app.calculators.dwell_time import DwellTimeCalculator, human_duration
from app.calculators.ktu import KtuCalculator
from app.calculators.summary import SummaryCalculator
from app.calculators.task_load import TaskLoadCalculator


def test_dwell_time_closes_moves_deletes_and_reopens() -> None:
    start = datetime(2026, 12, 1, 9)
    events = [
        {
            "id": 1,
            "action_type": "task.created",
            "entity_id": 10,
            "project_id": 7,
            "board_id": 3,
            "user_id": 20,
            "created_at": start,
            "metadata": {"task_id": 10, "column_id": 1},
        },
        {
            "id": 2,
            "action_type": "task.moved",
            "entity_id": 10,
            "project_id": 7,
            "board_id": 3,
            "user_id": 21,
            "created_at": start + timedelta(hours=5),
            "metadata": {"task_id": 10, "new_column_id": 2},
        },
        {
            "id": 3,
            "action_type": "task.deleted",
            "entity_id": 10,
            "project_id": 7,
            "board_id": 3,
            "user_id": 20,
            "created_at": start + timedelta(hours=8),
            "metadata": {"task_id": 10},
        },
        {
            "id": 4,
            "action_type": "task.restored",
            "entity_id": 10,
            "project_id": 7,
            "board_id": 3,
            "user_id": 20,
            "created_at": start + timedelta(hours=10),
            "metadata": {"task_id": 10, "column_id": 2},
        },
    ]

    rows = DwellTimeCalculator().build_intervals(events)

    assert [(row["column_id"], row["dwell_seconds"]) for row in rows] == [
        (1, 18_000),
        (2, 10_800),
        (2, None),
    ]
    assert rows[-1]["left_at"] is None
    assert rows[0]["project_id"] == 7
    assert rows[1]["user_id"] == 21


def test_dwell_time_parses_metadata_and_duration_formats() -> None:
    events = [
        {
            "id": 1,
            "action_type": "task.created",
            "entity_id": 12,
            "project_id": 2,
            "board_id": 5,
            "user_id": 9,
            "created_at": "2026-12-01T10:00:00",
            "metadata": '{"task_id":12,"column_id":"4"}',
        }
    ]
    assert DwellTimeCalculator().build_intervals(events)[0]["column_id"] == 4
    assert human_duration(90_061) == "1 day 1 hour"
    assert human_duration(None) == "0 seconds"
    assert human_duration(25, is_final=True) == "final"


def test_task_load_tracks_reassignment_completion_delete_and_restore() -> None:
    first = datetime(2026, 12, 10, 8)
    events = [
        {
            "id": 1,
            "action_type": "task.created",
            "entity_id": 1,
            "project_id": 3,
            "created_at": first,
            "metadata": {"task_id": 1, "assigned_to": 40, "is_final": False},
        },
        {
            "id": 2,
            "action_type": "task.created",
            "entity_id": 2,
            "project_id": 3,
            "created_at": first,
            "metadata": {"task_id": 2, "assigned_to": 40, "is_final": True},
        },
        {
            "id": 3,
            "action_type": "task.assigned",
            "entity_id": 1,
            "project_id": 3,
            "created_at": first + timedelta(days=1),
            "metadata": {"task_id": 1, "new_assignee_id": 41},
        },
        {
            "id": 4,
            "action_type": "task.deleted",
            "entity_id": 2,
            "project_id": 3,
            "created_at": first + timedelta(days=2),
            "metadata": {"task_id": 2},
        },
        {
            "id": 5,
            "action_type": "task.restored",
            "entity_id": 2,
            "project_id": 3,
            "created_at": first + timedelta(days=3),
            "metadata": {"task_id": 2},
        },
    ]
    rows = TaskLoadCalculator().daily_snapshots(events)
    day_one = [row for row in rows if row["date"] == first.date()]
    day_two = [row for row in rows if row["date"] == (first + timedelta(days=1)).date()]
    day_three = [row for row in rows if row["date"] == (first + timedelta(days=2)).date()]
    day_four = [row for row in rows if row["date"] == (first + timedelta(days=3)).date()]
    assert {row["user_id"]: row["total_tasks"] for row in day_one} == {40: 2}
    assert {row["user_id"]: row["total_tasks"] for row in day_two} == {40: 1, 41: 1}
    assert {row["user_id"]: row["total_tasks"] for row in day_three} == {40: 0, 41: 1}
    assert {row["user_id"]: row["completed_tasks"] for row in day_four} == {40: 1, 41: 0}


def test_task_load_ignores_invalid_project_and_empty_input() -> None:
    event = {
        "id": 1,
        "action_type": "task.created",
        "entity_id": 1,
        "project_id": 0,
        "created_at": datetime(2026, 12, 1),
        "metadata": {"task_id": 1, "assigned_to": 4},
    }
    assert TaskLoadCalculator().daily_snapshots([]) == []
    assert TaskLoadCalculator().daily_snapshots([event]) == []


def test_ktu_uses_completed_weight_over_all_weighted_tasks() -> None:
    tasks = [
        {"user_id": 10, "is_final": True, "weight": "5.25"},
        {"user_id": 11, "is_final": False, "weight": Decimal("2.75")},
        {"user_id": None, "is_final": True, "weight": 100},
        {"user_id": 12, "is_final": True, "weight": -2},
        {"user_id": 13, "is_final": True, "weight": "bad"},
    ]
    rows = KtuCalculator().calculate(tasks)
    assert rows == [
        {
            "user_id": 10,
            "user_sp_sum": Decimal("5.25"),
            "total_sp_sum": Decimal("108.00"),
            "ktu_value": Decimal("4.86"),
        },
        {
            "user_id": 11,
            "user_sp_sum": Decimal("0"),
            "total_sp_sum": Decimal("108.00"),
            "ktu_value": Decimal("0.00"),
        },
    ]
    assert KtuCalculator().calculate([{"user_id": 10, "weight": 0, "is_final": True}]) == []


def test_summary_generates_all_scopes_and_event_metrics() -> None:
    start = datetime(2026, 12, 1, 9)
    events = [
        {
            "id": 1,
            "action_type": "task.created",
            "user_id": 4,
            "project_id": 5,
            "board_id": 6,
            "company_id": 7,
            "created_at": start,
            "metadata": {
                "task_id": 8,
                "assigned_to": 4,
                "column_id": 10,
                "is_final": False,
            },
        },
        {
            "id": 2,
            "action_type": "task.moved",
            "user_id": 4,
            "project_id": 5,
            "board_id": 6,
            "company_id": 7,
            "created_at": start + timedelta(hours=5),
            "metadata": {"task_id": 8, "is_final": True},
        },
    ]
    rows = SummaryCalculator().calculate(events)
    values = {
        (row["scope_type"], row["scope_id"], row["metric_key"]): row["metric_value"] for row in rows
    }
    for scope in (("system", 0), ("user", 4), ("project", 5), ("board", 6), ("company", 7)):
        assert values[(scope[0], scope[1], "total_actions")] == 2
        assert values[(scope[0], scope[1], "tasks_completed")] == 1
