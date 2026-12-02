import json

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request

from .store import execute, session

from .review import router as review_router

router = APIRouter()
router.include_router(review_router)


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
def cases(request: Request, limit: int = Query(50, ge=1, le=200)):
    with session(request.app.state.claims_db) as db:
        rows = execute(db, """SELECT case_id,claim_id,priority,score,risk_cents FROM cf_case
                    ORDER BY priority,score DESC,case_id LIMIT ?""", (limit,)).fetchall()
    return {"items": [dict(row) for row in rows]}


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
            "lines": [{"claim_line_id": l["id"], "paid_cents": l["paid"],
                       "patient_responsibility_cents": l["patient"], "carc": l["carc"]}
                      for l in record["lines"] if l["paid"] is not None]}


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
