"""Persist independent Person 3 reviews of completed A2A results, using stored sources."""
import hashlib
import json
from dataclasses import asdict
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, HTTPException
from sqlalchemy import select, text

from app.api.claims import Session
from app.models.claims import Case, Claim, Document, RoutingOutbox
from app.schemas.claims import ClaimPayload
from verification_learning.integrity_platform import Finding, Proposal, canonical_json, review_proposal
from verification_learning.persistence import append_audit, audit_status

router = APIRouter()


def digest(value):
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


def review_result(result, claim, documents, proposals=None):
    """No agent-supplied source snapshot is trusted as independent evidence."""
    if result.get("errors"):
        raise ValueError("Investigation has unresolved errors")
    findings = [Finding(**{k: v for k, v in item.items() if k in Finding.__dataclass_fields__})
                for item in result.get("findings", [])]
    findings = [Finding(**{**asdict(item), "amount_usd": Decimal(str(item.amount_usd))}) for item in findings]
    # Hashes are observations reported by investigators, never manufactured from current sources.
    hashes = dict(result.get("evidence_hashes", {}))
    for finding in findings:
        for ref, observed in finding.workings.get("content_hashes", {}).items():
            if ref in hashes and hashes[ref] != observed:
                raise ValueError("Investigators reported conflicting evidence hashes")
            hashes[ref] = observed
    stored = {doc["doc_id"]: doc for doc in documents}
    sources = {"payer_id": claim.payer_id, "dos": str(claim.service_date or claim.submitted_at.date()),
               "documents": stored, "evidence_hashes": hashes, "policies": {}, "recomputed_lines": {}, "authorizations": {},
               "claim_lines": [{"claim_line_id": x.id, "cpt": x.cpt} for x in claim.lines],
               "duplicate_line_ids": [x.id for x in claim.lines if x.duplicate]}
    for doc in documents:
        if doc["kind"] == "policy":
            sources["policies"][doc["doc_id"] + "#fixture"] = {
                "payer_id": claim.payer_id, "effective_from": "2020-01-01"}
    for line in claim.lines:
        expected = max(Decimal(0), line.contract_rate * line.units - line.patient_responsibility)
        delta = None if line.paid is None else expected - line.paid
        if delta is not None:
            sources["recomputed_lines"][line.id] = {
                "kind": ("underpayment" if delta > 0 else "overpayment")
                if abs(delta) > max(Decimal(5), expected * Decimal('.02')) else None,
                "amount_usd": str(abs(delta))}
        auth = stored.get(line.authorization_ref)
        sources["authorizations"][line.id] = {"on_file": bool(auth and auth["kind"] == "authorization"),
                                              "valid_on_dos": bool(auth and auth["kind"] == "authorization"),
                                              "amount_usd": str(expected) if line.paid == 0 else "0"}
    reviews = []
    known_lines = {x.id for x in claim.lines}
    if not findings or any(f.claim_line_id not in known_lines for f in findings):
        raise ValueError("Findings are missing or outside the stored claim")
    for raw in proposals or [result.get("proposal")]:
        if not raw or not set(raw["claim_line_ids"]) <= known_lines:
            raise ValueError("Proposal is missing or outside the stored claim")
        values = {k: v for k, v in raw.items() if k in Proposal.__dataclass_fields__}
        values['expected_recovery_usd'] = Decimal(str(values['expected_recovery_usd']))
        values['filing_deadline'] = date.fromisoformat(values['filing_deadline']) if values.get('filing_deadline') else None
        proposal = Proposal(**values)
        critique, verification = review_proposal(proposal, findings, sources,
                                                 as_of=claim.as_of or date.today())
        reviews.append({"proposal": raw, "critique": asdict(critique), "verification": asdict(verification)})
    return json.loads(canonical_json({"reviews": reviews, "sources": sources,
                                     "human_approval": "not_requested", "synthetic": True}))


async def verify_case(session, case_id):
    case = await session.scalar(select(Case).where(Case.id == case_id).with_for_update())
    if not case:
        raise HTTPException(404, "Case not found")
    route = await session.scalar(select(RoutingOutbox).where(RoutingOutbox.case_id == case_id))
    if not route or route.task_state != "TASK_STATE_COMPLETED":
        raise HTTPException(409, "Investigation has not completed")
    snapshot = route.task_snapshot
    existing = (await session.execute(text('SELECT payload, content_hash FROM ops.verification WHERE task_id=:id'),
                                      {"id": route.task_id})).mappings().first()
    if existing:
        if (digest(existing['payload']) != existing['content_hash']
                or existing['payload']['investigation_hash'] != digest(snapshot)):
            raise HTTPException(409, "Stored verification integrity check failed")
        return existing['payload']
    artifacts = {item['name']: item['parts'][0]['data'] for item in snapshot.get('artifacts', [])}
    result = artifacts.get('claim-investigation-result', {})
    claim = ClaimPayload.model_validate((await session.get(Claim, case.claim_id)).payload)
    docs = [{"doc_id": d.id, "kind": d.kind, "text": d.text, "content_hash": d.content_hash,
             "page_map": d.page_map} for d in await session.scalars(select(Document).where(Document.claim_id == claim.id))]
    plan = artifacts.get('claim-resolution-plan', {}).get('proposals')
    if any(p.get('case_id') != case_id for p in (plan or [result.get('proposal') or {}])):
        raise HTTPException(409, "Proposal case mismatch")
    try:
        payload = review_result(result, claim, docs, plan)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(409, "Investigation is not reviewable") from exc
    payload.update(case_id=case_id, task_id=route.task_id, investigation_hash=digest(snapshot))
    verdicts = [r['verification']['verdict'] for r in payload['reviews']]
    case.status = 'verification_rejected' if 'rejected' in verdicts else 'needs_review'
    await session.execute(text('''INSERT INTO ops.verification(task_id,case_id,payload,content_hash)
        VALUES (:id,:case,CAST(:payload AS jsonb),:hash)'''),
        {"id": route.task_id, "case": case_id, "payload": canonical_json(payload), "hash": digest(payload)})
    await append_audit(session, case_id, 'verification:' + route.task_id,
                       {'task_id': route.task_id, 'content_hash': digest(payload), 'verdicts': verdicts})
    return payload


@router.post('/cases/{case_id}/verify')
async def verify(case_id: str, session: Session):
    result = await verify_case(session, case_id)
    await session.commit()
    return result


@router.get('/cases/{case_id}/verification')
async def get_verification(case_id: str, session: Session):
    row = (await session.execute(text('SELECT payload, content_hash FROM ops.verification WHERE case_id=:id ORDER BY created_at DESC LIMIT 1'),
                                 {"id": case_id})).mappings().first()
    if not row:
        raise HTTPException(404, 'No verification yet')
    return {**row['payload'], "integrity_ok": digest(row['payload']) == row['content_hash']}


@router.get('/learning/memory')
async def memories(session: Session, agent: str, payer_id: str = '', cpt: str = '',
                   carc: str = '', skill: str = '', top_k: int = 5, q: str = ''):
    """Recall narrowly scoped tool hints from independently rejected checks only."""
    rows = (await session.execute(text('SELECT payload, content_hash FROM ops.verification ORDER BY created_at DESC LIMIT 1000'))).mappings()
    output = []
    for row in rows:
        payload = row['payload']
        if digest(payload) != row['content_hash'] or payload['sources']['payer_id'] != payer_id:
            continue
        for item in payload['reviews']:
            if item['verification']['verdict'] != 'rejected':
                continue
            for check in item['verification']['checks']:
                if check['ok'] or check['severity'] != 'hard':
                    continue
                hint = {'audit': 'recompute_line', 'evidence': 'find_span'}.get(agent)
                prefix = {'audit': 'V-01:', 'evidence': 'V-03'}.get(agent)
                if not hint or not check['check_id'].startswith(prefix):
                    continue
                # Match the original line context; never broaden a case-specific correction.
                matching = [line for line in payload['sources']['claim_lines']
                            if line['cpt'] == cpt and (agent != 'audit' or check['check_id'] == 'V-01:' + line['claim_line_id'])]
                if not matching:
                    continue
                output.append({'memory_id': digest({'task': payload['task_id'], 'check': check['check_id']}),
                               'scope': {'payer_id': payer_id, 'cpt': cpt}, 'tool_hint': hint,
                               'source': 'validator', 'text': check['name']})
    unique = {item['memory_id']: item for item in output}
    return {'memories': list(unique.values())[:max(1, min(top_k, 20))]}


@router.get('/learning/instructions/{agent}')
async def instructions(agent: str, session: Session):
    row = (await session.execute(text("SELECT version,instructions FROM ops.instruction_version WHERE agent=:agent ORDER BY version DESC LIMIT 1"), {'agent': agent})).mappings().first()
    if not row:
        raise HTTPException(404, 'No benchmark-approved publication; use versioned local instructions')
    return {'version': str(row['version']), 'instructions': row['instructions']}


@router.get('/cases/{case_id}/audit')
async def audit(case_id: str, session: Session):
    if not await session.get(Case, case_id):
        raise HTTPException(404, 'Case not found')
    return await audit_status(session, case_id)
