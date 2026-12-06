import asyncio
from decimal import Decimal
from functools import partial

import httpx
from test_mesh import mesh, wait_for  # noqa: F401

from app.claims.load import load
from app.claims.store import execute, session, sqlite_db
from app.claims.worker import deliver_one
from common.envelope import TaskEnvelope
from router.dispatch import dispatch


def test_screened_hero_reaches_proposal(mesh):  # noqa: F811 -- imported pytest fixture
    folder, *_ = mesh
    factory = partial(sqlite_db, folder / "claims.db")
    load(factory, 1, 42)

    async def run():
        async with httpx.AsyncClient(timeout=30) as http:
            async def send(data, version):
                return await dispatch(http, TaskEnvelope(**data), version)
            with session(factory) as db:
                assert await deliver_one(db, send)
                route = execute(db, "SELECT * FROM cf_route WHERE case_id='CASE-0042'").fetchone()
            task = await wait_for(http, "resolution", route["task_id"], "COMPLETED")
            proposal = task["artifacts"][0]["parts"][0]["data"]["proposal"]
            assert proposal["action"] == "appeal"
            assert Decimal(proposal["expected_recovery_usd"]) == Decimal("5458.12")
            assert proposal["open_questions"] == []

    asyncio.run(run())
