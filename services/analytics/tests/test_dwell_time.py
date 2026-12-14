from datetime import datetime, timedelta

from app.calculators.dwell_time import DwellTimeCalculator, human_duration


def test_moves_create_close_and_open_intervals_in_chronological_order() -> None:
    start = datetime(2026, 12, 4, 8, 15)
    events = [
        {
            "id": 503,
            "action_type": "task.moved",
            "entity_id": 8601,
            "project_id": 760,
            "board_id": 761,
            "user_id": 41,
            "created_at": start + timedelta(hours=9),
            "metadata": {"task_id": 8601, "new_column_id": 864},
        },
        {
            "id": 501,
            "action_type": "task.created",
            "entity_id": 8601,
            "project_id": 760,
            "board_id": 761,
            "user_id": 40,
            "created_at": start,
            "metadata": {"task_id": 8601, "column_id": 862},
        },
        {
            "id": 502,
            "action_type": "task.moved",
            "entity_id": 8601,
            "project_id": 760,
            "board_id": 761,
            "user_id": 42,
            "created_at": start + timedelta(hours=3),
            "metadata": {"task_id": 8601, "old_column_id": 862, "new_column_id": 863},
        },
    ]

    intervals = DwellTimeCalculator().build_intervals(events)

    assert [(row["column_id"], row["dwell_seconds"]) for row in intervals] == [
        (862, 10_800),
        (863, 21_600),
        (864, None),
    ]
    assert intervals[-1]["left_at"] is None
    assert intervals[0]["project_id"] == 760


def test_task_can_reenter_same_column_within_one_second() -> None:
    entered_at = datetime(2026, 12, 15, 11, 42, 18)
    events = [
        {
            "id": 601,
            "action_type": "task.created",
            "entity_id": 8601,
            "project_id": 760,
            "board_id": 761,
            "user_id": 41,
            "created_at": entered_at,
            "metadata": {"task_id": 8601, "column_id": 862},
        },
        {
            "id": 602,
            "action_type": "task.moved",
            "entity_id": 8601,
            "project_id": 760,
            "board_id": 761,
            "user_id": 42,
            "created_at": entered_at,
            "metadata": {"task_id": 8601, "new_column_id": 863},
        },
        {
            "id": 603,
            "action_type": "task.deleted",
            "entity_id": 8601,
            "project_id": 760,
            "board_id": 761,
            "user_id": 42,
            "created_at": entered_at,
            "metadata": {"task_id": 8601},
        },
        {
            "id": 604,
            "action_type": "task.restored",
            "entity_id": 8601,
            "project_id": 760,
            "board_id": 761,
            "user_id": 41,
            "created_at": entered_at,
            "metadata": {"task_id": 8601, "column_id": 862},
        },
    ]

    intervals = DwellTimeCalculator().build_intervals(events)

    assert [row["column_id"] for row in intervals] == [862, 863, 862]
    assert [row["entered_at"] for row in intervals] == [entered_at] * 3
    assert [row["left_at"] for row in intervals] == [entered_at, entered_at, None]
    assert [row["dwell_seconds"] for row in intervals] == [0, 0, None]


def test_final_duration_format_is_explicit() -> None:
    assert human_duration(99_999, is_final=True) == "final"
    assert human_duration(7_200) == "2 hours"
