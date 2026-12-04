"""Read projections and synthetic scenario controls for the browser demo."""
import asyncio
import json
from datetime import timedelta
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .review import actor_for
from .store import execute, ingest, session
from .world import AS_OF, PAYERS, corpus

router = APIRouter()


@router.get("/workspace/overview")
def overview(request: Request):
    with session(request.app.state.claims_db) as db:
        totals = execute(db, """SELECT COUNT(*) AS cases, COALESCE(SUM(risk_cents),0) AS risk_cents,
             SUM(CASE WHEN priority='P0' THEN 1 ELSE 0 END) AS urgent FROM cf_case""").fetchone()
        count = execute(db, "SELECT COUNT(*) AS n FROM cf_claim").fetchone()["n"]
        recovered = execute(db, "SELECT COALESCE(SUM(recovered_cents),0) AS n FROM cf_payer_decision").fetchone()["n"]
    return {**dict(totals), "claims": count, "recovered_cents": recovered}


@router.get("/reviews/{proposal_id}")
def review_status(proposal_id: str, request: Request, authorization: str | None = Header(None)):
    actor_for(authorization)
    with session(request.app.state.claims_db) as db:
        proposal = execute(db, "SELECT * FROM cf_review WHERE proposal_id=?", (proposal_id,)).fetchone()
        if not proposal:
            raise HTTPException(404, "Proposal unavailable")
        result = execute(db, "SELECT * FROM cf_payer_decision WHERE proposal_id=?", (proposal_id,)).fetchone()
        events = execute(db, "SELECT version,actor,decision FROM cf_review_log WHERE proposal_id=? ORDER BY version",
                         (proposal_id,)).fetchall()
    return {"proposal": dict(proposal), "payer": dict(result) if result else None,
            "events": [dict(event) for event in events]}


@router.get("/workspace/routing/{case_id}")
def routing(case_id: str, request: Request):
    with session(request.app.state.claims_db) as db:
        row = execute(db, "SELECT task_id,attempts FROM cf_route WHERE case_id=?", (case_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Routing status unavailable")
    return dict(row)


class Scenario(BaseModel):
    preset: str


@router.post("/demo/scenarios")
def inject(body: Scenario, request: Request, authorization: str | None = Header(None)):
    actor_for(authorization)
    # Use representative records from the checked synthetic screening corpus.
    source = {"authorization": 60, "medical_necessity": 1, "underpayment": 6, "bundling": 2, "clean": 10}
    if body.preset not in source:
        raise HTTPException(422, "Choose a supported synthetic preset")
    index = source[body.preset]
    record = list(corpus(index + 1, 42))[index][0]
    suffix = uuid4().hex[:12]
    record.update(claim_id=f"CLM-{suffix}", case_id=f"CASE-{suffix}", payer=PAYERS[0],
                  deadline=str(AS_OF + timedelta(days=10)))
    for position, line in enumerate(record["lines"]):
        line["id"] = f"LINE-{suffix}-{position}"
        line["evidence"] = {kind: f"DOC-{suffix}-{position}-{kind}" for kind in line["evidence"]}
    with session(request.app.state.claims_db) as db:
        result = ingest(db, record)
    return {"claim_id": record["claim_id"], "case_id": record["case_id"] if result["reasons"] else None}


def revisions(factory):
    with session(factory) as db:
        cases = execute(db, "SELECT COUNT(*) AS n FROM cf_case").fetchone()["n"]
        version = execute(db, "SELECT COALESCE(SUM(version),0) AS n FROM cf_review").fetchone()["n"]
        routed = execute(db, "SELECT COUNT(*) AS n FROM cf_route WHERE task_id IS NOT NULL").fetchone()["n"]
    return f"{cases}:{version}:{routed}"


@router.get("/stream")
def stream(request: Request):
    async def changes():
        previous = None
        while not await request.is_disconnected():
            current = await asyncio.to_thread(revisions, request.app.state.claims_db)
            if current != previous:
                yield f"event: workspace.updated\ndata: {json.dumps({'revision': current})}\n\n"
                previous = current
            else:
                yield ": keepalive\n\n"
            await asyncio.sleep(2)
    return StreamingResponse(changes(), media_type="text/event-stream",
                             headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})
