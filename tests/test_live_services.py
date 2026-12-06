"""Opt in only against empty, disposable Redis and PostgreSQL services."""
import json
import os
import unittest

from app.claims.intake import DEAD, RAW, consume, events, make_groups, setup
from app.claims.store import execute, postgres_db, session
from app.claims.world import corpus


@unittest.skipUnless(os.getenv("CLAIMFORGE_LIVE_TEST") == "1", "requires disposable live services")
class LiveIntake(unittest.TestCase):
    def test_replay_recovery_and_dead_letter(self):
        from redis import Redis
        client = Redis.from_url(os.environ["REDIS_URL"],decode_responses=True)
        self.assertFalse(client.exists(RAW), "Use an empty Redis instance")
        make_groups(client)
        with session(postgres_db) as db:
            setup(db)
            self.assertEqual(execute(db,"SELECT count(*) AS n FROM cf_claim").fetchone()["n"],0)
        for _ in range(2):
            for claim, _ in corpus(100,42):
                for item in reversed(list(events(claim))):
                    client.xadd(RAW,{"event":json.dumps(item)})
        client.xadd(RAW,{"event":"invalid"})
        client.xreadgroup("ingest","worker-that-stopped",{RAW:">"},count=2)
        consume(client,postgres_db,once=True,idle_ms=0)
        with session(postgres_db) as db:
            self.assertEqual(execute(db,"SELECT count(*) AS n FROM cf_claim").fetchone()["n"],100)
            hero = execute(db,"SELECT risk_cents FROM cf_case WHERE case_id='CASE-0042'").fetchone()
            self.assertEqual(hero["risk_cents"],545812)
            routes = execute(db,"SELECT count(*) AS n FROM cf_route").fetchone()["n"]
            self.assertEqual(routes,execute(db,"SELECT count(*) AS n FROM cf_case").fetchone()["n"])
        from fastapi.testclient import TestClient

        from app.claims.api import demo_app
        page = TestClient(demo_app(postgres_db)).get("/cases", params={
            "payer": "golden-state", "carc": "197", "cpt": "81479",
            "reason": "R-05", "routing": "queued", "due_by": "2027-01-01",
            "min_cents": 500000, "sort": "risk",
        })
        self.assertEqual(page.status_code, 200)
        self.assertEqual([item["case_id"] for item in page.json()["items"]], ["CASE-0042"])
        self.assertEqual(client.xlen(DEAD),1)
        self.assertEqual(client.xpending(RAW,"ingest")["pending"],0)
