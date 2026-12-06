"""Stored synthetic-source tools used by deterministic agents over HTTP.
These fixture policies are not real payer policy or production adjudication.
"""

import os
from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy import select

from app.api.claims import Session
from app.models.claims import Claim, Document
from app.schemas.claims import ClaimPayload
from screening.rules import DENIAL_CODES

router = APIRouter()


async def fixture_claim(session: Session, x_claim_id: Annotated[str | None, Header()] = None):
    if os.getenv("CLAIMFORGE_MODE", "fixture") != "fixture":
        raise HTTPException(503, "Synthetic tool endpoints are disabled outside fixture mode")
    if not x_claim_id:
        raise HTTPException(400, "X-Claim-ID is required for scoped agent tools")
    row = await session.get(Claim, x_claim_id)
    if not row:
        raise HTTPException(404, "Claim not found")
    return ClaimPayload.model_validate(row.payload)


Scoped = Annotated[ClaimPayload, Depends(fixture_claim)]


def member_scope(claim, member, dos):
    if member != claim.patient_id or dos != (claim.service_date or claim.submitted_at.date()):
        raise HTTPException(403, "Member or service date is outside claim scope")


def payer_scope(claim, payer):
    if payer != claim.payer_id:
        raise HTTPException(403, "Payer is outside claim scope")


def line_scope(claim, line_id):
    line = next((x for x in claim.lines if x.id == line_id), None)
    if not line:
        raise HTTPException(404, "Claim line not found in scope")
    return line


async def document_row(session, doc_id, claim_id=None):
    row = await session.get(Document, doc_id)
    if not row:
        raise HTTPException(404, "Document not found")
    if claim_id and row.claim_id != claim_id:
        raise HTTPException(403, "Document is outside claim scope")
    return row


def document_json(row):
    return {
        "doc_id": row.id,
        "claim_id": row.claim_id,
        "kind": row.kind,
        "text": row.text,
        "page_map": row.page_map,
        "content_hash": row.content_hash,
    }


@router.get("/claims/{claim_id}/documents")
async def documents(claim_id: str, session: Session, x_claim_id: Annotated[str | None, Header()] = None):
    if x_claim_id and x_claim_id != claim_id:
        raise HTTPException(403, "Claim scope mismatch")
    if not await session.get(Claim, claim_id):
        raise HTTPException(404, "Claim not found")
    rows = await session.scalars(select(Document).where(Document.claim_id == claim_id).order_by(Document.id))
    return {"documents": [document_json(row) for row in rows]}


@router.get("/documents/{doc_id}")
async def document(doc_id: str, session: Session, x_claim_id: Annotated[str | None, Header()] = None):
    return document_json(await document_row(session, doc_id, x_claim_id))


@router.get("/documents/{doc_id}/content", response_class=PlainTextResponse)
async def content(doc_id: str, session: Session):
    return (await document_row(session, doc_id)).text


@router.get("/documents/{doc_id}/spans")
async def spans(
    doc_id: str,
    session: Session,
    query: str = Query(min_length=1, max_length=500),
    x_claim_id: Annotated[str | None, Header()] = None,
):
    row = await document_row(session, doc_id, x_claim_id)
    # Exact offsets into stored text; do not casefold into a different-length string.
    start = row.text.find(query)
    return (
        {}
        if start < 0
        else {"ref": f"{row.id}#p1:{start}-{start + len(query)}", "content_hash": row.content_hash}
    )


@router.get("/claims/{claim_id}/remits")
async def remits(claim_id: str, session: Session):
    row = await session.get(Claim, claim_id)
    if not row:
        raise HTTPException(404, "Claim not found")
    data = ClaimPayload.model_validate(row.payload)
    return {
        "claim_id": claim_id,
        "payer_id": data.payer_id,
        "lines": [
            {
                "claim_line_id": line.id,
                "paid": str(line.paid),
                "patient_responsibility": str(line.patient_responsibility),
                "carc": line.carc,
            }
            for line in data.lines
            if line.paid is not None
        ],
    }


async def policy_refs(session, claim):
    row = await session.scalar(
        select(Document).where(Document.claim_id == claim.id, Document.kind == "policy")
    )
    return [f"{row.id}#fixture"] if row else []


@router.get("/policies")
async def policy(session: Session, claim: Scoped, payer: str, cpt: str):
    payer_scope(claim, payer)
    lines = [x for x in claim.lines if x.cpt == cpt]
    if not lines:
        raise HTTPException(404, "Procedure not found")
    return {
        "authorization_required": any(x.authorization_required for x in lines),
        "policy_refs": await policy_refs(session, claim),
        "synthetic": True,
    }


@router.get("/policies/{policy_id}")
async def policy_detail(policy_id: str, session: Session):
    row = await document_row(session, policy_id)
    if row.kind != "policy":
        raise HTTPException(404, "Policy not found")
    claim = ClaimPayload.model_validate((await session.get(Claim, row.claim_id)).payload)
    from common.policy_refs import fixture_policy
    sections = fixture_policy("POL-GS-01")["sections"]
    kinds = sorted({kind for section in sections.values() for kind in section["finding_kinds"]})
    return {"policy_id": row.id, "payer_id": claim.payer_id, "effective_from": "2020-01-01",
            "sections": {"fixture": {"finding_kinds": kinds}}, "synthetic": True}


@router.get("/tools/policy-search")
async def policy_search(session: Session, claim: Scoped, payer: str, q: str):
    payer_scope(claim, payer)
    return {"policy_refs": await policy_refs(session, claim), "synthetic": True}


@router.get("/tools/eligibility")
async def eligibility(claim: Scoped, member: str, dos: date):
    member_scope(claim, member, dos)
    return {"active": claim.eligible, "synthetic": True}


@router.get("/tools/coverage-order")
async def coverage_order(claim: Scoped, member: str, dos: date):
    member_scope(claim, member, dos)
    return {"payer_order": claim.payer_order}


@router.get("/tools/authorizations")
async def authorizations(session: Session, claim: Scoped, member: str, cpt: str, dos: date):
    member_scope(claim, member, dos)
    supported = []
    for line in claim.lines:
        if line.cpt == cpt and line.authorization_ref:
            row = await session.get(Document, line.authorization_ref)
            if row and row.claim_id == claim.id and row.kind == "authorization":
                supported.append(line)
    amount = sum(
        (
            max(Decimal(0), x.contract_rate * x.units - x.patient_responsibility)
            for x in supported
            if x.paid == 0 and x.carc in {"197", "15"}
        ),
        Decimal(0),
    )
    return {
        "on_file": bool(supported),
        "valid_on_dos": bool(supported),
        "denied_amount_usd": str(amount),
        "policy_refs": await policy_refs(session, claim),
        "synthetic": True,
    }


@router.get("/tools/dx-coverage")
async def dx_coverage(
    session: Session, claim: Scoped, payer: str, cpt: str, icd_list: Annotated[list[str], Query()] = []
):
    payer_scope(claim, payer)
    return {
        "covered": all(x.diagnosis_covered for x in claim.lines if x.cpt == cpt),
        "policy_refs": await policy_refs(session, claim),
    }


@router.get("/tools/contract-rate")
async def rate(claim: Scoped, payer: str, cpt: str, dos: date):
    payer_scope(claim, payer)
    if dos != (claim.service_date or claim.submitted_at.date()):
        raise HTTPException(403, "Date mismatch")
    values = {x.contract_rate for x in claim.lines if x.cpt == cpt}
    if len(values) != 1:
        raise HTTPException(409, "No unambiguous fixture rate")
    return {"rate": str(values.pop())}


@router.get("/tools/recompute-line")
async def recompute(session: Session, claim: Scoped, claim_line_id: str):
    line = line_scope(claim, claim_line_id)
    expected = max(Decimal(0), line.contract_rate * line.units - line.patient_responsibility)
    delta = None if line.paid is None else expected - line.paid
    tolerance = max(Decimal(5), expected * Decimal("0.02"))
    denied = line.paid == 0 and line.carc in DENIAL_CODES
    kind = None
    if delta is not None and not denied and abs(delta) > tolerance:
        kind = "underpayment" if delta > 0 else "overpayment"
    refs = []
    if line.contract_ref:
        row = await session.get(Document, line.contract_ref)
        if row and row.claim_id == claim.id:
            refs.append(f"{row.id}#p1:0-{len(row.text)}")
    return {
        "kind": kind,
        "amount_usd": str(abs(delta)) if kind else "0",
        "evidence_refs": refs,
        "policy_refs": await policy_refs(session, claim),
        "workings": {
            "rate": str(line.contract_rate),
            "units": line.units,
            "patient_responsibility": str(line.patient_responsibility),
            "expected": str(expected),
            "paid": None if line.paid is None else str(line.paid),
            "variance": None if delta is None else str(delta),
            "tolerance": str(tolerance),
        },
    }


@router.get("/tools/duplicates")
async def duplicates(claim: Scoped, claim_line_id: str):
    return {"duplicate": line_scope(claim, claim_line_id).duplicate}


@router.get("/tools/ncci-ptp")
async def ptp(claim: Scoped, code_a: str, code_b: str):
    return {
        "incorrect_bundling": any(
            x.carc == "97" and x.distinct_specimen_ref for x in claim.lines if x.cpt in {code_a, code_b}
        ),
        "synthetic": True,
    }


@router.get("/tools/mue")
async def mue(claim: Scoped, cpt: str, units: int):
    limits = [x.mue_limit for x in claim.lines if x.cpt == cpt]
    if not limits:
        raise HTTPException(404, "Procedure not found")
    return {"exceeded": units > min(limits), "synthetic": True}


@router.get("/tools/reconcile-remit")
async def reconcile(claim: Scoped, claim_id: str):
    if claim_id != claim.id:
        raise HTTPException(403, "Claim scope mismatch")
    return {"claim_id": claim.id, "carc": [x.carc for x in claim.lines if x.carc]}


@router.get("/tools/documentation-packet")
async def packet(
    session: Session, claim: Scoped, claim_id: str, required_kinds: Annotated[list[str], Query()] = []
):
    if claim_id != claim.id:
        raise HTTPException(403, "Claim scope mismatch")
    kinds = set((await session.scalars(select(Document.kind).where(Document.claim_id == claim.id))).all())
    return {
        "missing": sorted(set(required_kinds) - kinds),
        "inconsistent": [],
        "policy_refs": await policy_refs(session, claim),
    }
