import argparse
import asyncio
from datetime import date, datetime

from sqlalchemy import delete, select

from app.calculators.ktu import KtuCalculator
from app.infrastructure.core_reader import CoreReader
from app.infrastructure.db import SessionFactory
from app.infrastructure.models import KtuRecord


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Calculate KTU for a project or all projects")
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--project-id", type=int)
    selection.add_argument("--all", action="store_true")
    parser.add_argument("--from", dest="period_start", type=date.fromisoformat, default=None)
    parser.add_argument("--to", dest="period_end", type=date.fromisoformat, default=None)
    return parser


async def run(args: argparse.Namespace) -> int:
    today = date.today()
    start = args.period_start or today.replace(day=1)
    end = args.period_end or today
    if start > end or end > today:
        raise ValueError("The KTU period must be valid and cannot end in the future")

    async with SessionFactory() as session:
        if args.all:
            project_ids = (
                await session.scalars(
                    select(__import__("sqlalchemy").text("id FROM project ORDER BY id"))
                )
            ).all()
            ids = [int(project_id) for project_id in project_ids]
        else:
            ids = [args.project_id]

        reader = CoreReader()
        calculator = KtuCalculator()
        total_rows = 0
        for project_id in ids:
            tasks = await reader.ktu_tasks(session, int(project_id), start, end)
            rows = calculator.calculate(tasks)
            await session.execute(
                delete(KtuRecord).where(
                    KtuRecord.project_id == int(project_id),
                    KtuRecord.period_start == start,
                    KtuRecord.period_end == end,
                )
            )
            now = datetime.utcnow()
            session.add_all(
                [
                    KtuRecord(
                        user_id=row["user_id"],
                        project_id=int(project_id),
                        period_start=start,
                        period_end=end,
                        user_sp_sum=row["user_sp_sum"],
                        total_sp_sum=row["total_sp_sum"],
                        ktu_value=row["ktu_value"],
                        calculated_at=now,
                    )
                    for row in rows
                ]
            )
            total_rows += len(rows)
        await session.commit()
    return total_rows


def main() -> None:
    args = build_parser().parse_args()
    count = asyncio.run(run(args))
    print(f"KTU calculation completed: {count} records")


if __name__ == "__main__":
    main()
