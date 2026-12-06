"""Single-run drain or continuous worker. Pending messages survive worker restarts."""

import argparse
import asyncio
import json
import os

from redis.asyncio import Redis
from redis.exceptions import ResponseError

from app.core.config import Settings
from app.db.session import build_engine
from ingest.pipeline import ingest, publish_pending, screen_event


async def ensure_group(redis, stream, group):
    try:
        await redis.xgroup_create(stream, group, id="0", mkstream=True)
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


async def drain(redis, engine, stream, group, handler):
    await ensure_group(redis, stream, group)
    consumer = "worker"
    handled = failed = 0
    while True:
        # One worker per group in this initial implementation. Restart reads its pending list.
        batches = await redis.xreadgroup(group, consumer, {stream: "0"}, count=200)
        if not batches or not batches[0][1]:
            batches = await redis.xreadgroup(group, consumer, {stream: ">"}, count=200)
        if not batches:
            break
        for _, messages in batches:
            for message_id, fields in messages:
                attempt_key = f"retries:{group}"
                try:
                    await handler(engine, json.loads(fields["event"]))
                except (ValueError, KeyError) as exc:
                    attempts = await redis.hincrby(attempt_key, message_id, 1)
                    if attempts < 3:
                        await asyncio.sleep(0.05 * attempts)
                        continue
                    # MULTI makes dead-letter publication + acknowledgment atomic in Redis.
                    pipe = redis.pipeline(transaction=True)
                    pipe.xadd(
                        "claims.dead_letter",
                        {
                            "stream": stream,
                            "message_id": message_id,
                            "event": fields.get("event", ""),
                            "error_type": type(exc).__name__,
                            "attempts": str(attempts),
                        },
                    )
                    pipe.xack(stream, group, message_id)
                    pipe.hdel(attempt_key, message_id)
                    await pipe.execute()
                    failed += 1
                else:
                    pipe = redis.pipeline(transaction=True)
                    pipe.xack(stream, group, message_id)
                    pipe.hdel(attempt_key, message_id)
                    await pipe.execute()
                    handled += 1
    return {"handled": handled, "dead_lettered": failed}


async def run(once=False):
    engine = build_engine(Settings())
    redis = Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True)
    try:
        while True:
            intake = await drain(redis, engine, "claims.raw", "ingest", ingest)
            published = await publish_pending(engine, redis)
            screening = await drain(redis, engine, "claims.events", "screening", screen_event)
            print(json.dumps({"ingest": intake, "published": published, "screening": screening}))
            if once:
                break
            await asyncio.sleep(1)
    finally:
        await redis.aclose()
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    asyncio.run(run(parser.parse_args().once))
