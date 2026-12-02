import json
import os
import tempfile
import unittest
from functools import partial
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.claims.api import demo_app
from app.claims.intake import Event, events, project, setup
from app.claims.review import seed_hero_review, setup_review
from app.claims.store import execute, session, sqlite_db
from app.claims.world import corpus


class DemoJourney(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.factory = partial(sqlite_db, Path(tmp.name) / "demo.db")
        self.client = TestClient(demo_app(self.factory))
        actors = [{"id":n,"role":r,"token":n} for n,r in
                  (("alice","analyst"),("bob","manager"),("eve","analyst"))]
        patcher = patch.dict(os.environ, {"CLAIMFORGE_REVIEW_ACTORS":json.dumps(actors)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.hero, _ = next(corpus(1,42))
        with session(self.factory) as db:
            setup(db)
            setup_review(db)

    def project(self, event):
        with session(self.factory) as db:
            project(db, Event.model_validate(event).normalized())

    def seed(self):
        for event in reversed(list(events(self.hero))):
            self.project(event)
        with session(self.factory) as db:
            seed_hero_review(db)

    def decision(self, actor, kind, version, note=""):
        return self.client.post("/reviews/PROP-0042/decision",headers={"Authorization":"Bearer "+actor},
                                json={"decision":kind,"version":version,"note":note})

    def submit(self):
        return self.client.post("/payer-sim/submissions",headers={"Authorization":"Bearer alice"},
                                json={"proposal_id":"PROP-0042"})

    def test_full_hero(self):
        self.seed()
        self.assertEqual(self.submit().status_code,409)
        self.assertEqual(self.decision("bob","approve",1).status_code,403)
        self.assertEqual(self.decision("alice","approve",1).json()["state"],"needs_manager")
        self.assertEqual(self.submit().status_code,409)
        self.assertEqual(self.decision("alice","approve",2).status_code,403)
        self.assertEqual(self.decision("bob","approve",2).json()["state"],"approved")
        result = self.submit().json()
        self.assertEqual(result["recovered_cents"],545812)
        self.assertEqual(result,self.submit().json())
        self.assertEqual(result["outcome"],"overturned")

    def test_edit_and_version(self):
        self.seed()
        self.assertEqual(self.decision("alice","edit",1,"Check rate").status_code,200)
        self.assertEqual(self.decision("alice","approve",2).status_code,403)
        self.assertEqual(self.decision("eve","approve",1).status_code,409)
        self.assertEqual(self.decision("eve","approve",2).status_code,200)
        self.assertEqual(self.decision("invalid","approve",3).status_code,403)

    def test_replay_and_conflicts(self):
        self.seed()
        for event in events(self.hero):
            self.project(event)
            self.project(dict(event,event_id=event["event_id"]+"-replay"))
        event = next(events(self.hero))
        event["payload"]["payer"]="different"
        with self.assertRaises(ValueError):
            self.project(event)
        with session(self.factory) as db:
            self.assertEqual(execute(db,"SELECT COUNT(*) AS n FROM cf_route").fetchone()["n"],1)

    def test_history_and_missing_remit(self):
        self.hero["history"] = True
        for line in self.hero["lines"]:
            line["paid"] = None
        self.project(next(events(self.hero)))
        self.assertEqual(self.client.get("/claims/CLM-10423").status_code,200)
        self.assertEqual(self.client.get("/cases/CASE-0042").status_code,404)
