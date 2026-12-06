"""Human approvals and payer-simulator closure for the seeded hero proposal."""
import hashlib
import hmac
import json
import os
import sqlite3
from datetime import date
from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field

from .store import execute, session
from .world import AS_OF

router = APIRouter()
PROPOSAL = "PROP-0042"


def setup_review(db):
    execute(db, """CREATE TABLE IF NOT EXISTS cf_review (
        proposal_id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cf_case,
        state TEXT NOT NULL, editor TEXT, analyst TEXT, manager TEXT, note TEXT NOT NULL,
        version INTEGER NOT NULL, deadline TEXT NOT NULL, recovery BIGINT NOT NULL)""")
    execute(db, """CREATE TABLE IF NOT EXISTS cf_review_log (
        proposal_id TEXT NOT NULL REFERENCES cf_review, version INTEGER NOT NULL,
        actor TEXT NOT NULL, decision TEXT NOT NULL, PRIMARY KEY (proposal_id,version))""")
    execute(db, """CREATE TABLE IF NOT EXISTS cf_payer_decision (
        proposal_id TEXT PRIMARY KEY REFERENCES cf_review, outcome TEXT NOT NULL,
        recovered_cents BIGINT NOT NULL, evidence_refs TEXT NOT NULL)""")


def seed_hero_review(db):
    case = execute(db, """SELECT c.risk_cents,h.payload FROM cf_case c JOIN cf_claim h
        ON c.claim_id=h.claim_id WHERE c.case_id='CASE-0042'""").fetchone()
    if not case or case["risk_cents"] != 545812:
        raise ValueError("Seed the PRD hero case before its review fixture")
    deadline = json.loads(case["payload"])["deadline"]
    execute(db, """INSERT INTO cf_review VALUES (?, ?, 'needs_analyst',NULL,NULL,NULL,'',1,?,?)
                ON CONFLICT(proposal_id) DO NOTHING""", (PROPOSAL,"CASE-0042",deadline,case["risk_cents"]))


class Decision(BaseModel):
    decision: Literal["approve","reject","edit"]
    version: int = Field(ge=1)
    note: str = Field(default="",max_length=2000)


def actor_for(header):
    # Operators provision distinct bearer tokens and human identities in the environment.
    actors = json.loads(os.getenv("CLAIMFORGE_REVIEW_ACTORS", "[]"))
    scheme, _, token = (header or "").partition(" ")
    if not token or scheme.lower() != "bearer":
        raise HTTPException(401, "Review credential required")
    matches = [a for a in actors if hmac.compare_digest(a["token"].encode(), token.encode())]
    if len(matches) != 1 or matches[0]["role"] not in {"analyst","manager"} or not matches[0]["id"]:
        raise HTTPException(403, "Unknown or ambiguous reviewer")
    return matches[0]


@router.get("/reviews/queue")
def queue(request: Request, authorization: str | None = Header(None)):
    actor_for(authorization)
    with session(request.app.state.claims_db) as db:
        return {"items":[dict(r) for r in execute(db, """SELECT * FROM cf_review
                 WHERE state IN ('needs_analyst','needs_manager','approved') ORDER BY proposal_id""").fetchall()]}


def locked(db, proposal):
    if isinstance(db, sqlite3.Connection):
        execute(db,"BEGIN IMMEDIATE")
        suffix = ""
    else:
        suffix = " FOR UPDATE"
    row = execute(db,"SELECT * FROM cf_review WHERE proposal_id=?" + suffix,(proposal,)).fetchone()
    if not row:
        raise HTTPException(404, "Unknown proposal")
    return row


@router.post("/reviews/{proposal}/decision")
def decide(proposal: str, body: Decision, request: Request, authorization: str | None = Header(None)):
    actor = actor_for(authorization)
    with session(request.app.state.claims_db) as db:
        row = locked(db, proposal)
        if row["version"] != body.version or row["state"] not in {"needs_analyst","needs_manager"}:
            raise HTTPException(409,"Refresh proposal before deciding")
        editor, analyst, manager = row["editor"], row["analyst"], row["manager"]
        note = row["note"]
        if body.decision == "edit":
            if not body.note.strip():
                raise HTTPException(422,"An edit requires a review note")
            state, editor, analyst, manager, note = "needs_analyst", actor["id"], None, None, body.note
        elif body.decision == "reject":
            if not body.note.strip():
                raise HTTPException(422, "Rejection requires a review note")
            state, note = "rejected", body.note
        else:
            edited = execute(db,"SELECT 1 FROM cf_review_log WHERE proposal_id=? AND actor=? AND decision='edit'",
                             (proposal, actor["id"])).fetchone()
            if edited or actor["id"] == analyst:
                raise HTTPException(403,"Approval requires an independent reviewer")
            if row["state"] == "needs_analyst" and actor["role"] == "analyst":
                analyst = actor["id"]
                state = "needs_manager" if row["recovery"] > 500000 else "approved"
            elif row["state"] == "needs_manager" and actor["role"] == "manager":
                manager, state = actor["id"], "approved"
            else:
                raise HTTPException(403,"Approval requires the assigned role")
        version = body.version + 1
        execute(db,"UPDATE cf_review SET state=?,editor=?,analyst=?,manager=?,note=?,version=? WHERE proposal_id=?",
                (state,editor,analyst,manager,note,version,proposal))
        execute(db,"INSERT INTO cf_review_log VALUES (?,?,?,?)",(proposal,version,actor["id"],body.decision))
    return {"state":state,"version":version}


class Submission(BaseModel):
    proposal_id: str


@router.post("/payer-sim/submissions")
def submit(body: Submission, request: Request, authorization: str | None = Header(None)):
    actor = actor_for(authorization)
    with session(request.app.state.claims_db) as db:
        row = locked(db, body.proposal_id)
        prior = execute(db,"SELECT * FROM cf_payer_decision WHERE proposal_id=?",(body.proposal_id,)).fetchone()
        if prior:
            return {**dict(prior),"evidence_refs":json.loads(prior["evidence_refs"])}
        if row["state"] != "approved":
            raise HTTPException(409,"Required approvals are outstanding")
        if date.fromisoformat(row["deadline"]) < AS_OF:
            raise HTTPException(409,"Filing window has closed on the simulated clock")
        # Deterministic hero payout uses the seeded documents, not request data.
        docs = execute(db,"""SELECT d.doc_id,d.payload FROM cf_document d JOIN cf_case c ON c.claim_id=d.claim_id
                           WHERE c.case_id=? ORDER BY d.doc_id""",(row["case_id"],)).fetchall()
        refs = []
        for doc in docs:
            record = json.loads(doc["payload"])
            if hashlib.sha256(record["text"].encode()).hexdigest() == record["content_hash"]:
                refs.append(doc["doc_id"])
        overturned = {"DOC-AUTH-42","CON-GS-B"}.issubset(refs)
        outcome = "overturned" if overturned else "upheld"
        recovered = row["recovery"] if overturned else 0
        execute(db,"INSERT INTO cf_payer_decision VALUES (?,?,?,?)",
                (body.proposal_id,outcome,recovered,json.dumps(refs)))
        execute(db,"UPDATE cf_review SET state='closed',version=version+1 WHERE proposal_id=?",(body.proposal_id,))
        execute(db,"INSERT INTO cf_review_log VALUES (?,?,?,?)",
                (body.proposal_id,row["version"]+1,actor["id"],outcome))
    return {"proposal_id":body.proposal_id,"outcome":outcome,"recovered_cents":recovered,"evidence_refs":refs}
