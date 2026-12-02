"""Fixture dispatch only. Replace with Person 2's idempotent A2A helper when available."""

import asyncio
import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.db.session import build_engine
from app.models.claims import RoutingOutbox


async def dispatch(engine):
    count = 0
    while True:
        async with async_sessionmaker(engine)() as session, session.begin():
            rows = list(
                (
                    await session.scalars(
                        select(RoutingOutbox)
                        .where(RoutingOutbox.delivered.is_(False))
                        .order_by(RoutingOutbox.id)
                        .limit(200)
                        .with_for_update(skip_locked=True)
                    )
                ).all()
            )
            if not rows:
                break
            for row in rows:
                row.task_id = "FIXTURE-" + row.id
                row.transport = "fixture"
                row.delivered = True
                count += 1
    return count


async def main():
    engine = build_engine(Settings())
    try:
        print(json.dumps({"fixture_dispatched": await dispatch(engine), "real_agent_calls": 0}))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
