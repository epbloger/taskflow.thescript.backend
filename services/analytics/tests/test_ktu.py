from decimal import Decimal

from app.calculators.ktu import KtuCalculator


def test_ktu_uses_completed_work_and_keeps_unfinished_weight_in_denominator() -> None:
    tasks = [
        {"user_id": 510, "is_final": True, "weight": Decimal("3.5")},
        {"user_id": 511, "is_final": False, "weight": Decimal("4.5")},
        {"user_id": 512, "is_final": True, "weight": None},
        {"user_id": 513, "is_final": True, "weight": "invalid"},
        {"user_id": 514, "is_final": True, "weight": -2},
    ]

    rows = KtuCalculator().calculate(tasks)

    assert rows == [
        {
            "user_id": 510,
            "user_sp_sum": Decimal("3.50"),
            "total_sp_sum": Decimal("8.00"),
            "ktu_value": Decimal("43.75"),
        },
        {
            "user_id": 511,
            "user_sp_sum": Decimal("0"),
            "total_sp_sum": Decimal("8.00"),
            "ktu_value": Decimal("0.00"),
        },
    ]


def test_ktu_returns_no_rows_when_project_has_no_positive_story_points() -> None:
    assert (
        KtuCalculator().calculate(
            [
                {"user_id": 510, "is_final": True, "weight": 0},
                {"user_id": 511, "is_final": True, "weight": "-1.25"},
                {"user_id": 512, "is_final": True, "weight": "not-a-number"},
            ]
        )
        == []
    )
