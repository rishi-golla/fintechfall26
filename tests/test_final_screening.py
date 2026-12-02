import asyncio
import tempfile
import unittest
from functools import partial
from pathlib import Path

from fastapi.testclient import TestClient

from app.claims.api import demo_app
from app.claims.load import load
from app.claims.store import execute, ingest, session, sqlite_db
from app.claims.worker import deliver_one
from app.claims.world import corpus


class ScreeningDemo(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.factory = partial(sqlite_db, Path(directory.name) / "claims.db")
        self.report = load(self.factory, 250, 42)

    def test_hero_and_queue(self):
        client = TestClient(demo_app(self.factory))
        hero = client.get("/cases/CASE-0042").json()
        self.assertEqual(hero["risk_cents"], 545812)
        self.assertEqual({r["rule"] for r in hero["reasons"]}, {"R-01","R-02","R-03","R-05"})
        self.assertEqual(self.report["missed_rules"] + self.report["unexpected_rules"], 0)
        first = client.get("/claims?limit=2&flagged=true").json()
        second = client.get("/claims", params=dict(limit=2,flagged=True,cursor=first["next_cursor"])).json()
        self.assertLess(first["items"][-1]["claim_id"], second["items"][0]["claim_id"])

    def test_receiver_dedupes_after_sender_crash(self):
        remote = {}
        async def send(data, version):
            key = data["case_id"], version
            return {"id": remote.setdefault(key, "task-001")}
        with self.assertRaises(InterruptedError):
            with session(self.factory) as db:
                asyncio.run(deliver_one(db, send))
                raise InterruptedError("process lost before local commit")
        with session(self.factory) as db:
            asyncio.run(deliver_one(db, send))
            completed = execute(db, "SELECT COUNT(*) AS n FROM cf_route WHERE task_id IS NOT NULL").fetchone()
        self.assertEqual(completed["n"], 1)
        self.assertEqual(len(remote), 1)

    def test_history_and_conflicting_replay(self):
        hero, _ = next(corpus(1, 42))
        with session(self.factory) as db:
            with self.assertRaises(ValueError):
                ingest(db, dict(hero, payer="different"))
            history = dict(hero, claim_id="CLM-H", case_id="CASE-H", history=True)
            history["lines"] = [dict(line, evidence={}) for line in hero["lines"]]
            ingest(db, history)
            self.assertIsNone(execute(db, "SELECT * FROM cf_route WHERE case_id='CASE-H'").fetchone())


if __name__ == "__main__":
    unittest.main()
