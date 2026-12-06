"""Retry blocked, rejected or failed cases: python scripts/requeue.py [CASE-ID ...] (default: all)."""
import asyncio
import sys

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.db.session import build_engine
from app.requeue import RETRYABLE, requeue_case


async def main(ids):
    engine = build_engine(Settings())
    async with async_sessionmaker(engine)() as session:
        if not ids:
            ids = (await session.execute(text("SELECT id FROM ops.case WHERE status = ANY(:s) ORDER BY id"),
                                         {'s': sorted(RETRYABLE)})).scalars().all()
        for case_id in ids:
            try:
                print(await requeue_case(session, case_id))
                await session.commit()
            except (LookupError, ValueError) as exc:
                await session.rollback()
                print({'case_id': case_id, 'skipped': str(exc)})
    await engine.dispose()


if __name__ == '__main__':
    asyncio.run(main(sys.argv[1:]))
