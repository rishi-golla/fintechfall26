"""Dispatch the fixture hero case through the same first-hop function as a router worker."""
import asyncio
import json

import httpx

from common.fixtures import hero
from common.wire import get_task
from router.dispatch import dispatch


async def main():
    async with httpx.AsyncClient(timeout=5) as http:
        task = await dispatch(http, hero(), "hero-v1")
        async with asyncio.timeout(45):
            while task["status"]["state"] in {"TASK_STATE_SUBMITTED", "TASK_STATE_WORKING"}:
                await asyncio.sleep(.2)
                task = await get_task(http, "resolution", task["id"])
        if task["status"]["state"] != "TASK_STATE_COMPLETED":
            raise SystemExit(json.dumps(task, indent=2))
        print(json.dumps(task["artifacts"][0]["parts"][0]["data"], indent=2))


if __name__ == "__main__":
    asyncio.run(main())
