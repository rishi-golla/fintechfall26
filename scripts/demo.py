"""Run inside the backend container: python scripts/demo.py --count 500."""

import argparse
import asyncio
import json
import time

from sqlalchemy import func, select

from app.core.config import Settings
from app.db.session import build_engine
from app.models.claims import Case, Claim, RoutingOutbox, ScreenResult
from ingest.worker import run
from router.main import dispatch
from sim.main import main as publish


async def counts(engine):
    async with engine.connect() as conn:
        return {
            name: await conn.scalar(select(func.count()).select_from(model))
            for name, model in [
                ("claims", Claim),
                ("screened", ScreenResult),
                ("cases", Case),
                ("outbox", RoutingOutbox),
            ]
        }


async def main(count, seed):
    engine = build_engine(Settings())
    started = time.monotonic()
    try:
        await publish(count, seed)
        await run(once=True)
        async with engine.connect() as conn:
            first, last = f"CLM-{seed}-00000", f"CLM-{seed}-{count - 1:05d}"
            stored = await conn.scalar(
                select(func.count()).select_from(Claim).where(Claim.id.between(first, last))
            )
            screened = await conn.scalar(
                select(func.count())
                .select_from(ScreenResult)
                .where(ScreenResult.claim_id.between(first, last))
            )
            assert stored == count, f"Expected {count} claims, found {stored}"
            assert screened == count, f"Expected {count} screened claims, found {screened}"
        before = await counts(engine)
        await publish(count, seed)
        await run(once=True)
        after = await counts(engine)
        assert before == after, "Replay changed database counts"
        dispatched = await dispatch(engine)
        assert await dispatch(engine) == 0, "Fixture dispatch duplicated work"
        print(
            json.dumps(
                {
                    "counts": after,
                    "replay_safe": True,
                    "fixture_dispatched": dispatched,
                    "elapsed_seconds": round(time.monotonic() - started, 2),
                },
                indent=2,
            )
        )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=500)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if not 1 <= args.count <= 50000:
        parser.error("count must be between 1 and 50000")
    asyncio.run(main(args.count, args.seed))
