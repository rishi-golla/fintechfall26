"""Run the final hero on a temporary database and show each HTTP decision."""
import json
import os
import secrets
import tempfile
import threading
import time
from functools import partial
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import uvicorn

from .api import demo_app
from .intake import Event, events, project, setup
from .review import seed_hero_review
from .store import session, sqlite_db
from .world import corpus


def main():
    import socket
    actors = [{ "id":role, "role":role, "token":secrets.token_urlsafe(24)}
              for role in ("analyst","manager")]
    os.environ["CLAIMFORGE_REVIEW_ACTORS"] = json.dumps(actors)
    with tempfile.TemporaryDirectory() as directory, socket.socket() as listener:
        factory = partial(sqlite_db, Path(directory)/"walkthrough.db")
        with session(factory) as db:
            setup(db)
            hero, _ = next(corpus(1,42))
            for raw in reversed(list(events(hero))):
                project(db, Event.model_validate(raw).normalized())
            seed_hero_review(db)
        listener.bind(("127.0.0.1",0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(demo_app(factory),log_level="error"))
        thread = threading.Thread(target=server.run,kwargs={"sockets":[listener]},daemon=True)
        thread.start()
        def call(path, payload=None, actor=None):
            headers = {"Content-Type":"application/json"}
            if actor:
                headers["Authorization"]="Bearer "+actor["token"]
            req = Request(f"http://127.0.0.1:{port}"+path,
                          data=json.dumps(payload).encode() if payload else None,headers=headers)
            with urlopen(req,timeout=5) as reply:
                return json.load(reply)
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.03)
            case = call("/cases/CASE-0042")
            print(f"{case['case_id']} | {case['claim_id']} | ${case['risk_cents']/100:,.2f} at risk")
            docs = call("/claims/CLM-10423/documents")["documents"]
            print("Evidence:", ", ".join(doc["doc_id"] for doc in docs))
            for version, actor in enumerate(actors,1):
                decision = call("/reviews/PROP-0042/decision", {"decision":"approve","version":version},actor)
                print(f"{actor['role']} approval -> {decision['state']}")
                if version == 1:
                    try:
                        call("/payer-sim/submissions", {"proposal_id":"PROP-0042"},actor)
                    except HTTPError as error:
                        if error.code != 409:
                            raise
                        print("Early submission blocked (HTTP 409)")
                    else:
                        raise AssertionError("Early submission unexpectedly succeeded")
            result = call("/payer-sim/submissions", {"proposal_id":"PROP-0042"},actors[0])
            print(f"Simulated payer: {result['outcome']} | ${result['recovered_cents']/100:,.2f} recovered")
        finally:
            server.should_exit = True
            thread.join(5)


if __name__ == "__main__":
    main()
