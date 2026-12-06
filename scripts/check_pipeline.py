"""Integration checks for an isolated migrated development stack; adds synthetic fixtures."""

import asyncio
import json
import os
import time

from redis.asyncio import Redis
from sqlalchemy import func, select

from app.core.config import Settings
from app.db.session import build_engine
from app.models.claims import ScreenResult
from ingest.pipeline import ingest, screen_event
from ingest.worker import drain
from sim.generator import generate


async def main():
    engine = build_engine(Settings())
    redis = Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
    try:
        event = next(generate(1, time.time_ns()))
        event["history"] = True
        assert await ingest(engine, event)
        assert not await ingest(engine, event)
        await screen_event(engine, event)
        async with engine.connect() as conn:
            assert (
                await conn.scalar(
                    select(func.count())
                    .select_from(ScreenResult)
                    .where(ScreenResult.claim_id == event["claim_id"])
                )
                == 0
            )
        conflict = json.loads(json.dumps(event))
        conflict["payload"]["lines"][0]["paid"] = "50.00"
        try:
            await ingest(engine, conflict)
        except ValueError:
            pass
        else:
            raise AssertionError("Conflicting event ID accepted")
        before = await redis.xlen("claims.dead_letter")
        await redis.xadd("claims.raw", {"event": "{broken-json"})
        result = await drain(redis, engine, "claims.raw", "ingest", ingest)
        assert result["dead_lettered"] == 1
        assert await redis.xlen("claims.dead_letter") == before + 1
        assert (await redis.xpending("claims.raw", "ingest"))["pending"] == 0
        print("PASS: history suppression, event conflict rejection, dedupe, three-attempt dead letter, ACK")
    finally:
        await redis.aclose()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
