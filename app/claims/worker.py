"""Drain the durable outbox using Person 2's router.dispatch integration."""
import asyncio
import json
import sqlite3
import time
from decimal import Decimal

from .store import execute, postgres_db, session
from .world import AS_OF


def envelope(claim, case):
    lines = claim["lines"]
    def dollars(cents):
        return str(Decimal(cents) / 100) if cents is not None else None
    # Resolution selects specialist skills by semantic reason, not by R-code.
    kinds = {"R-01":"coverage", "R-02":"underpayment", "R-03":"audit",
             "R-04":"bundling", "R-05":"missing_auth", "R-06":"medical_necessity",
             "R-07":"duplicates", "R-08":"timely_filing", "R-09":"eligibility",
             "R-10":"documentation", "R-11":"evidence"}
    reasons = {kinds[r["rule"]] for r in json.loads(case["reasons"])}
    required = sorted({kind for line in lines for kind in line["evidence"] if kind != "contract"})
    if required:
        reasons.add("documentation")
    subject = dict(payer_id=claim["payer"], member_id=claim["member"], dos=claim["dos"],
                   as_of=str(AS_OF), filing_deadline=claim["deadline"],
                   claim_line_ids=[line["id"] for line in lines], cpt=lines[0]["cpt"],
                   carc=lines[0]["carc"], screen_reasons=sorted(reasons),
                   required_kinds=required,
                   lines=[dict(id=line["id"], cpt=line["cpt"], units=line["units"], paid=dollars(line["paid"]),
                               rate=dollars(line["rate"]), patient=dollars(line["patient"]), carc=line["carc"],
                               denied=line["paid"] == 0 and bool(line["carc"])) for line in lines])
    return dict(task_type="investigate_case", case_id=case["case_id"], display_id=case["case_id"],
                claim_id=claim["claim_id"], priority=case["priority"], subject=subject)


async def deliver_one(db, send):
    # Hold one row lock over dispatch. A crash rolls back; the destination sees
    # the same case/version idempotency key on retry.
    local = isinstance(db, sqlite3.Connection)
    if local:
        db.execute("BEGIN IMMEDIATE")
    row = execute(db, """SELECT q.*, c.payload, r.attempts FROM cf_route r JOIN cf_case q
        ON q.case_id=r.case_id JOIN cf_claim c ON c.claim_id=q.claim_id
        WHERE r.task_id IS NULL AND r.retry_at<=? ORDER BY q.priority,q.score DESC,q.case_id
        LIMIT 1""" + ("" if local else " FOR UPDATE OF r SKIP LOCKED"), (int(time.time()),)).fetchone()
    if row is None:
        return False
    try:
        task = await send(envelope(json.loads(row["payload"]), row), row["version"])
        if not isinstance(task.get("id"), str) or not task["id"]:
            raise ValueError("Resolution returned no task ID")
    except Exception:
        attempts = row["attempts"] + 1
        execute(db, "UPDATE cf_route SET attempts=?,retry_at=? WHERE case_id=?",
                (attempts, int(time.time()) + min(300, 2**min(attempts, 8)), row["case_id"]))
        import logging
        logging.exception("Dispatch failed for %s", row["case_id"])
    else:
        execute(db, "UPDATE cf_route SET task_id=? WHERE case_id=?", (task["id"], row["case_id"]))
    return True


async def run():
    import httpx

    from common.envelope import TaskEnvelope
    from router.dispatch import dispatch
    async with httpx.AsyncClient(timeout=125) as http:
        async def send(data, version):
            return await dispatch(http, TaskEnvelope(**data), version)
        while True:
            with session(postgres_db) as db:
                worked = await deliver_one(db, send)
            if not worked:
                await asyncio.sleep(1)


if __name__ == "__main__":
    asyncio.run(run())
