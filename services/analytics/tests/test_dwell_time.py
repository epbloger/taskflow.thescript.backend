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


def test_final_duration_format_is_explicit() -> None:
    assert human_duration(99_999, is_final=True) == "final"
    assert human_duration(7_200) == "2 hours"
