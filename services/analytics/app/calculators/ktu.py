from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from typing import Any


class KtuCalculator:
    def calculate(self, tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        weighted = [task for task in tasks if self.weight(task.get("weight")) > 0]
        total = sum((self.weight(task.get("weight")) for task in weighted), Decimal("0"))
        if total <= 0:
            return []

        users = {int(task["user_id"]) for task in weighted if task.get("user_id") is not None}
        completed_by_user: dict[int, Decimal] = defaultdict(Decimal)
        for task in weighted:
            user_id = task.get("user_id")
            if task.get("is_final") and user_id is not None:
                completed_by_user[int(user_id)] += self.weight(task.get("weight"))

        rows: list[dict[str, Any]] = []
        for user_id in sorted(users):
            user_total = completed_by_user[user_id]
            percentage = (user_total * Decimal("100") / total).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            rows.append(
                {
                    "user_id": user_id,
                    "user_sp_sum": user_total,
                    "total_sp_sum": total,
                    "ktu_value": percentage,
                }
            )
        return rows

    @staticmethod
    def weight(value: Any) -> Decimal:
        try:
            weight = Decimal(str(value))
        except Exception:
            return Decimal("0")
        return weight if weight > 0 else Decimal("0")
