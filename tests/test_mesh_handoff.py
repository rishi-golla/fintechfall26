"""Dispatch the actual PostgreSQL outbox to the team mesh running in fixture mode."""
import asyncio
import os
import unittest
from decimal import Decimal

from app.claims.intake import Event, events, project, setup
from app.claims.store import execute, postgres_db, session
from app.claims.worker import deliver_one
from app.claims.world import corpus


@unittest.skipUnless(os.getenv("CLAIMFORGE_MESH_TEST") == "1", "requires running team agent mesh")
class MeshHandoff(unittest.TestCase):
    def test_hero(self):
        import httpx

        from common.config import SERVICES
        from common.envelope import TaskEnvelope
        from common.wire import get_task
        from router.dispatch import dispatch

        async def verify():
            async with httpx.AsyncClient(timeout=10) as http:
                async with asyncio.timeout(90):
                    for service in SERVICES.values():
                        while True:
                            try:
                                r = await http.get(service.url + "/.well-known/agent-card.json")
                                if r.is_success:
                                    break
                            except httpx.ConnectError:
                                pass
                            await asyncio.sleep(.3)
                async def send(env, version):
                    return await dispatch(http,TaskEnvelope(**env),version)
                with session(postgres_db) as db:
                    setup(db)
                    for event in events(next(corpus(1,42))[0]):
                        project(db,Event.model_validate(event).normalized())
                with session(postgres_db) as db:
                    self.assertTrue(await deliver_one(db,send))
                with session(postgres_db) as db:
                    task_id = execute(db,"SELECT task_id FROM cf_route WHERE case_id='CASE-0042'").fetchone()["task_id"]
                self.assertTrue(task_id)
                async with asyncio.timeout(90):
                    while True:
                        task = await get_task(http,"resolution",task_id)
                        state = task["status"]["state"]
                        if state not in {"TASK_STATE_SUBMITTED","TASK_STATE_WORKING"}:
                            break
                        await asyncio.sleep(.3)
                self.assertEqual(state,"TASK_STATE_COMPLETED",str(task))
                proposal = task["artifacts"][0]["parts"][0]["data"]["proposal"]
                self.assertEqual(proposal["action"],"appeal")
                self.assertEqual(Decimal(proposal["expected_recovery_usd"]),Decimal("5458.12"))
        asyncio.run(verify())
