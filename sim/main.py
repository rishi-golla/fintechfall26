import argparse
import asyncio
import json
import os

from redis.asyncio import Redis

from sim.generator import generate


async def main(count, seed, extended=False):
    from sim.extended import generate_extended

    redis = Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"))
    try:
        pipe = redis.pipeline(transaction=False)
        for i, event in enumerate((generate_extended if extended else generate)(count, seed), 1):
            pipe.xadd("claims.raw", {"event": json.dumps(event)})
            if i % 500 == 0:
                await pipe.execute()
        await pipe.execute()
        print(json.dumps({"published": count, "seed": seed}))
    finally:
        await redis.aclose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=500)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--extended", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.count <= 50000:
        parser.error("count must be between 1 and 50000")
    asyncio.run(main(args.count, args.seed, args.extended))
