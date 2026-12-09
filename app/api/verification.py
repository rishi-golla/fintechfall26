"""Persist independent Person 3 reviews of completed A2A results, using stored sources."""
import hashlib
import json
import os
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, HTTPException
from sqlalchemy import select, text

from app import auto_approval
from app.api.claims import Session
from app.learning import learned_rules
from app.models.claims import Case, Claim, Document, RoutingOutbox
from app.requeue import requeue_case
from app.schemas.claims import ClaimPayload
from common.review_client import MeshUnavailable
from verification_learning.integrity_platform import Finding, Proposal, canonical_json, review_proposal
from verification_learning.persistence import AGENTS, append_audit, audit_status

router = APIRouter()


def digest(value):
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


def parse_findings(items):
    findings = [Finding(**{k: v for k, v in item.items() if k in Finding.__dataclass_fields__}) for item in items]
    return [Finding(**{**asdict(item), "amount_usd": Decimal(str(item.amount_usd))}) for item in findings]


def collect_hashes(result, findings):
    """Hashes are observations reported by investigators, never manufactured from current sources."""
    hashes = dict(result.get("evidence_hashes", {}))
    for finding in findings:
        for ref, observed in finding.workings.get("content_hashes", {}).items():
            if ref in hashes and hashes[ref] != observed:
                raise ValueError("Investigators reported conflicting evidence hashes")
            hashes[ref] = observed
    return hashes


def parse_proposal(raw):
    values = {k: v for k, v in raw.items() if k in Proposal.__dataclass_fields__}
    values['expected_recovery_usd'] = Decimal(str(values['expected_recovery_usd']))
    values['filing_deadline'] = date.fromisoformat(values['filing_deadline']) if values.get('filing_deadline') else None
    return Proposal(**values)


def build_sources(claim, documents, hashes=None):
    """Independent source snapshot built only from stored claim and document records."""
    stored = {doc["doc_id"]: doc for doc in documents}
    sources = {"payer_id": claim.payer_id, "dos": str(claim.service_date or claim.submitted_at.date()),
               "documents": stored, "evidence_hashes": dict(hashes or {}), "policies": {}, "recomputed_lines": {},
               "authorizations": {}, "denial_support": {},
               "claim_lines": [{"claim_line_id": x.id, "cpt": x.cpt, "carc": x.carc} for x in claim.lines],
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
        denied_amount = str(expected) if line.paid == 0 else "0"
        receipt = stored.get(line.submission_receipt_ref)
        basis, record, kind = (("timely filing", receipt, "submission_receipt") if line.carc == "29"
                               else ("authorization", stored.get(line.authorization_ref), "authorization"))
        sources["denial_support"][line.id] = {"basis": basis, "amount_usd": denied_amount,
                                              "supported": bool(record and record["kind"] == kind)}
        auth = stored.get(line.authorization_ref)
        sources["authorizations"][line.id] = {"on_file": bool(auth and auth["kind"] == "authorization"),
                                              "valid_on_dos": bool(auth and auth["kind"] == "authorization"),
                                              "amount_usd": str(expected) if line.paid == 0 else "0"}
    return sources


def check_scope(result, claim, findings, raws):
    known_lines = {x.id for x in claim.lines}
    if not findings or any(f.claim_line_id not in known_lines for f in findings):
        raise ValueError("Findings are missing or outside the stored claim")
    for raw in raws:
        if not raw or not set(raw["claim_line_ids"]) <= known_lines:
            raise ValueError("Proposal is missing or outside the stored claim")


def package(reviews, sources):
    return json.loads(canonical_json({"reviews": reviews, "sources": sources,
                                     "human_approval": "not_requested", "synthetic": True}))


def review_result(result, claim, documents, proposals=None):
    """In-process review (tests and CLAIMFORGE_REVIEW_TRANSPORT=local)."""
    if result.get("errors"):
        raise ValueError("Investigation has unresolved errors")
    findings = parse_findings(result.get("findings", []))
    sources = build_sources(claim, documents, collect_hashes(result, findings))
    raws = proposals or [result.get("proposal")]
    check_scope(result, claim, findings, raws)
    reviews = []
    for raw in raws:
        critique, verification = review_proposal(parse_proposal(raw), findings, sources,
                                                 as_of=claim.as_of or date.today())
        reviews.append({"proposal": raw, "critique": asdict(critique), "verification": asdict(verification)})
    return package(reviews, sources)


async def review_result_mesh(result, claim, documents, proposals, case_id):
    """Critic and Validator run as separate A2A services; the Critic hands its concerns to the Validator."""
    from common.review_client import review_proposal_over_mesh
    if result.get("errors"):
        raise ValueError("Investigation has unresolved errors")
    findings = parse_findings(result.get("findings", []))
    hashes = collect_hashes(result, findings)
    sources = build_sources(claim, documents, hashes)
    raws = proposals or [result.get("proposal")]
    check_scope(result, claim, findings, raws)
    reviews = []
    for raw in raws:
        reviews.append(await review_proposal_over_mesh(
            case_id=case_id, claim_id=claim.id, raw=raw, findings=result.get("findings", []),
            hashes=hashes, as_of=str(claim.as_of or date.today())))
    return package(reviews, sources)


def only_unanswered(reviews):
    """True when the only thing stopping submission is that the model reviewer did not answer."""
    held = [r['verification'] for r in reviews if r['verification']['verdict'] != 'verified']
    return bool(held) and all(v['verdict'] == 'needs_review' and v.get('model_review_unanswered') for v in held)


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
    if not result.get('findings') and not result.get('errors'):
        proposals = plan or [result.get('proposal') or {}]
        actions = {p.get('action') for p in proposals}
        if actions <= {'request_more_info', 'escalate', 'accept_denial'}:
            # Nothing supported a recovery, so there is nothing to verify: say why instead of blocking.
            if 'request_more_info' in actions:
                status, reason = 'awaiting_documentation', 'Required documentation is missing.'
            elif any(x.paid is None for x in claim.lines):
                status, reason = 'awaiting_remittance', 'The payer has not returned a remittance yet.'
            elif actions == {'escalate'} and not any(x.paid == 0 and x.carc for x in claim.lines):
                status, reason = 'no_action_needed', 'Investigators found no recoverable issue.'
            else:
                status, reason = 'denial_accepted', 'No recovery is supported, so the denial was accepted.'
            case.status = status
            route.last_error = reason
            await append_audit(session, case_id, 'no-findings:' + route.task_id,
                               {'task_id': route.task_id, 'status': status, 'actions': sorted(actions)})
            return {'case_id': case_id, 'task_id': route.task_id, 'reviews': [], 'status': status, 'reason': reason}
    try:
        if os.getenv('CLAIMFORGE_REVIEW_TRANSPORT', 'mesh') == 'local':
            payload = review_result(result, claim, docs, plan)
        else:
            payload = await review_result_mesh(result, claim, docs, plan, case_id)
    except MeshUnavailable as exc:
        raise HTTPException(503, f"Verification agents unavailable: {exc}") from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(409, f"Investigation is not reviewable: {exc}") from exc
    payload.update(case_id=case_id, task_id=route.task_id, investigation_hash=digest(snapshot))
    verdicts = [r['verification']['verdict'] for r in payload['reviews']]
    automatic, reason = auto_approval.route(payload['reviews'], (await session.get(Claim, case.claim_id)).payload)
    # Submitting closes the case below; everything else ends here and is never sent.
    case.status = 'verification_rejected'
    payload['routing'] = {'automatic': automatic, 'reason': reason}
    await session.execute(text('''INSERT INTO ops.verification(task_id,case_id,payload,content_hash)
        VALUES (:id,:case,CAST(:payload AS jsonb),:hash)'''),
        {"id": route.task_id, "case": case_id, "payload": canonical_json(payload), "hash": digest(payload)})
    await append_audit(session, case_id, 'verification:' + route.task_id,
                       {'task_id': route.task_id, 'content_hash': digest(payload), 'verdicts': verdicts})
    if automatic:
        review_payload = {"investigation": result, "plan": {"proposals": [r['proposal'] for r in payload['reviews']]}}
        await session.execute(text("""INSERT INTO ops.proposal_review(id,case_id,task_id,payload,status)
            VALUES(:id,:case,:task,CAST(:payload AS jsonb),'pending') ON CONFLICT(id) DO NOTHING"""),
            {"id":"PROP-"+case_id,"case":case_id,"task":route.task_id,"payload":canonical_json(review_payload)})
        await auto_approval.submit(session, case, "PROP-"+case_id, payload['reviews'], reason)
    elif only_unanswered(payload['reviews']):
        await session.flush()
        try:
            await requeue_case(session, case_id)
        except ValueError:
            pass  # retry limit reached: the case stays unsent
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
    """Recall lessons for this payer and test, plus tool hints from independently rejected checks."""
    rows = (await session.execute(text('SELECT payload, content_hash FROM ops.verification ORDER BY created_at DESC LIMIT 1000'))).mappings()
    lessons = (await session.execute(text('''SELECT id,lesson FROM ops.lesson WHERE agent=:agent
        AND payer_id=:payer AND cpt=:cpt ORDER BY created_at DESC LIMIT 5'''),
        {'agent': agent, 'payer': payer_id, 'cpt': cpt})).mappings().all()
    output = [{'memory_id': x['id'], 'scope': {'payer_id': payer_id, 'cpt': cpt}, 'lesson': x['lesson'],
               'source': 'validator'} for x in lessons]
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


async def active_instructions(session, agent):
    """Published (or local) instructions with the learned rules appended; None when there is nothing to add."""
    row = (await session.execute(text("SELECT version,instructions FROM ops.instruction_version WHERE agent=:agent ORDER BY version DESC LIMIT 1"), {'agent': agent})).mappings().first()
    rules = await learned_rules(session, agent)
    if not row and not rules:
        return None
    if row:
        version, body = row['version'], row['instructions']
    else:
        body = (Path(__file__).resolve().parents[2] / 'agents' / agent / 'instructions.md').read_text()
        version = int(body.splitlines()[0].removeprefix('# Version ').strip())
    added = ''.join('\nLearned: ' + rule for rule in rules)
    return {'version': str(version + len(rules)), 'instructions': body.rstrip() + added, 'rules': rules}


@router.get('/learning/instructions/{agent}')
async def instructions(agent: str, session: Session):
    active = await active_instructions(session, agent) if agent in AGENTS else None
    if not active:
        raise HTTPException(404, 'Nothing published or learned; use versioned local instructions')
    return {'version': active['version'], 'instructions': active['instructions']}


@router.get('/cases/{case_id}/audit')
async def audit(case_id: str, session: Session):
    if not await session.get(Case, case_id):
        raise HTTPException(404, 'Case not found')
    return await audit_status(session, case_id)
