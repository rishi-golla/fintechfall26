import json
import sqlite3
from datetime import date

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request

from .review import router as review_router
from .store import execute, session
from .workspace import router as workspace_router

router = APIRouter()
router.include_router(review_router)
router.include_router(workspace_router)


@router.get("/claims")
def claims(request: Request, payer: str | None = None, flagged: bool | None = None,
           cursor: str = "", limit: int = Query(50, ge=1, le=200)):
    filters = ["claim_id > ?"]
    args = [cursor]
    for field, value in (("payer", payer), ("flagged", None if flagged is None else int(flagged))):
        if value is not None:
            filters.append(field + " = ?")
            args.append(value)
    with session(request.app.state.claims_db) as db:
        rows = execute(db, "SELECT claim_id,payer,flagged FROM cf_claim WHERE " +
                       " AND ".join(filters) + " ORDER BY claim_id LIMIT ?", (*args, limit + 1)).fetchall()
    return {"items": [dict(r) for r in rows[:limit]],
            "next_cursor": rows[limit-1]["claim_id"] if len(rows) > limit else None}


@router.get("/claims/{claim_id}")
def claim(request: Request, claim_id: str):
    with session(request.app.state.claims_db) as db:
        row = execute(db, "SELECT payload FROM cf_claim WHERE claim_id=?", (claim_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Unknown claim")
    return json.loads(row["payload"])


@router.get("/cases")
def cases(request: Request, payer: str | None = None, priority: str | None = None,
          cpt: str | None = None, carc: str | None = None, reason: str | None = None,
          routing: str | None = Query(None, pattern="^(queued|assigned)$"),
          min_cents: int | None = Query(None, ge=0), max_cents: int | None = Query(None, ge=0),
          due_by: date | None = None, cursor: str | None = None, sort: str = Query("priority", pattern="^(priority|risk)$"),
          limit: int = Query(50, ge=1, le=200)):
    where, args = [], []
    for field, value in (("c.payer", payer), ("q.priority", priority)):
        if value is not None:
            where.append(field + "=?")
            args.append(value)
    order = "q.priority, q.score DESC, q.case_id" if sort == "priority" else "q.risk_cents DESC, q.case_id"
    with session(request.app.state.claims_db) as db:
        local = isinstance(db, sqlite3.Connection)
        for field, value in (("cpt", cpt), ("carc", carc)):
            if value:
                expression = (f"SELECT 1 FROM json_each(c.payload, '$.lines') l WHERE json_extract(l.value, '$.{field}')=?"
                              if local else f"SELECT 1 FROM jsonb_array_elements(c.payload::jsonb->'lines') AS l WHERE l->>'{field}'=?")
                where.append(f"EXISTS ({expression})")
                args.append(value.strip().upper())
        if reason:
            expression = ("SELECT 1 FROM json_each(q.reasons) r WHERE json_extract(r.value, '$.rule')=?"
                          if local else "SELECT 1 FROM jsonb_array_elements(q.reasons::jsonb) AS r WHERE r->>'rule'=?")
            where.append(f"EXISTS ({expression})")
            args.append(reason.upper())
        deadline_expr = "json_extract(c.payload, '$.deadline')" if local else "c.payload::jsonb->>'deadline'"
        for expression, value in (("q.risk_cents>=?", min_cents), ("q.risk_cents<=?", max_cents),
                                  (deadline_expr+"<=?", due_by.isoformat() if due_by else None)):
            if value is not None:
                where.append(expression)
                args.append(value)
        if routing:
            where.append("o.task_id IS NULL" if routing == "queued" else "o.task_id IS NOT NULL")
        if cursor:
            after = execute(db, "SELECT priority,score,risk_cents FROM cf_case WHERE case_id=?", (cursor,)).fetchone()
            if not after:
                raise HTTPException(422, "Invalid case cursor")
            if sort == "priority":
                where.append("(q.priority, -q.score, q.case_id) > (?, ?, ?)")
                args.extend((after["priority"], -after["score"], cursor))
            else:
                where.append("(-q.risk_cents, q.case_id) > (?, ?)")
                args.extend((-after["risk_cents"], cursor))
        filters = " WHERE " + " AND ".join(where) if where else ""
        rows = execute(db, """SELECT q.case_id,q.claim_id,q.priority,q.score,q.risk_cents,
                    q.reasons,c.payer,c.payload FROM cf_case q JOIN cf_claim c ON c.claim_id=q.claim_id
                    JOIN cf_route o ON o.case_id=q.case_id"""
                    + filters + " ORDER BY " + order + " LIMIT ?", (*args, limit+1)).fetchall()
    items = []
    for row in rows[:limit]:
        item = dict(row)
        item["deadline"] = json.loads(item.pop("payload"))["deadline"]
        item["reasons"] = sorted({reason["rule"] for reason in json.loads(item["reasons"])})
        items.append(item)
    return {"items": items, "next_cursor": items[-1]["case_id"] if len(rows)>limit else None}


@router.get("/cases/{case_id}")
def case(request: Request, case_id: str):
    with session(request.app.state.claims_db) as db:
        row = execute(db, "SELECT * FROM cf_case WHERE case_id=?", (case_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Unknown case")
    return {**dict(row), "reasons": json.loads(row["reasons"])}


def demo_app(factory):
    application = FastAPI(title="ClaimForge synthetic screening demo")
    application.state.claims_db = factory
    application.include_router(router)
    return application


@router.get("/claims/{claim_id}/remits")
def remits(request: Request, claim_id: str):
    record = claim(request, claim_id)
    return {"claim_id": claim_id, "payer": record["payer"],
            "lines": [{"claim_line_id": line["id"], "paid_cents": line["paid"],
                       "patient_responsibility_cents": line["patient"], "carc": line["carc"]}
                      for line in record["lines"] if line["paid"] is not None]}


@router.get("/claims/{claim_id}/documents")
def claim_documents(request: Request, claim_id: str):
    with session(request.app.state.claims_db) as db:
        if not execute(db, "SELECT 1 FROM cf_claim WHERE claim_id=?", (claim_id,)).fetchone():
            raise HTTPException(404, "Unknown claim")
        rows = execute(db, "SELECT payload FROM cf_document WHERE claim_id=? ORDER BY doc_id",
                       (claim_id,)).fetchall()
    return {"documents": [json.loads(row["payload"]) for row in rows]}


@router.get("/documents/{doc_id}")
def document(request: Request, doc_id: str):
    with session(request.app.state.claims_db) as db:
        row = execute(db, "SELECT payload FROM cf_document WHERE doc_id=?", (doc_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Unknown document")
    return json.loads(row["payload"])


@router.get("/documents/{doc_id}/spans")
def span(request: Request, doc_id: str, query: str = Query(min_length=1, max_length=500)):
    doc = document(request, doc_id)
    start = doc["text"].lower().find(query.lower())
    if start < 0:
        return {}
    return {"ref": f"{doc_id}#p1:{start}-{start+len(query)}", "content_hash": doc["content_hash"]}


@router.get("/documents/{doc_id}/content")
def content(request: Request, doc_id: str):
    from fastapi.responses import PlainTextResponse
    return PlainTextResponse(document(request, doc_id)["text"])
