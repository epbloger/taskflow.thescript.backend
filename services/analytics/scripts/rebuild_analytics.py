import argparse
import asyncio
from datetime import date

from app.infrastructure.db import SessionFactory
from app.orchestration.rebuild_service import RebuildService


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Rebuild analytics materialized data")
    parser.add_argument("--project-id", type=int, default=None)
    parser.add_argument("--from", dest="period_start", type=date.fromisoformat, default=None)
    parser.add_argument("--to", dest="period_end", type=date.fromisoformat, default=None)
    return parser


async def run(args: argparse.Namespace) -> dict[str, int]:
    async with SessionFactory() as session:
        return await RebuildService().rebuild(
            session,
            project_id=args.project_id,
            period_start=args.period_start,
            period_end=args.period_end,
        )


def main() -> None:
    args = build_parser().parse_args()
    result = asyncio.run(run(args))
    print("Analytics rebuild completed:", result)


if __name__ == "__main__":
    main()
