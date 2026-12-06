"""Dispatch one stored case and wait for an actual Resolution artifact."""

import argparse
import asyncio
import json
import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.verification import verify_case
from app.core.config import Settings
from app.db.session import build_engine
from app.models.claims import Case, RoutingOutbox
from router.main import dispatch


async def main(case_id, timeout=120):
    engine = build_engine(Settings())
    try:
        async with async_sessionmaker(engine)() as session:
            if not await session.get(Case, case_id):
                raise ValueError("Case not found; generate and ingest the extended corpus first")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            await dispatch(engine, case_id=case_id, limit=1)
            async with async_sessionmaker(engine)() as session:
                row = await session.scalar(select(RoutingOutbox).where(RoutingOutbox.case_id == case_id))
                if row and row.completed:
                    if row.task_state != "TASK_STATE_COMPLETED":
                        raise RuntimeError(json.dumps(row.task_snapshot))
                    result = row.task_snapshot["artifacts"][0]["parts"][0]["data"]
                    print(
                        json.dumps({"transport": "a2a", "task_id": row.task_id, "result": result}, indent=2)
                    )
                    if result.get("errors"):
                        raise RuntimeError("Investigation completed with errors")
                    review = await verify_case(session, case_id)
                    await session.commit()
                    print(json.dumps({"verification": review}, indent=2))
                    return result
            await asyncio.sleep(0.25)
        raise TimeoutError("No completed investigation; inspect agent logs and /cases/{id}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--case-id", default="CASE-0042")
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()
    asyncio.run(main(args.case_id, args.timeout))
