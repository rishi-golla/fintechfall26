from copy import deepcopy
from datetime import date

import pytest

from app.api.verification import digest, review_result
from app.schemas.claims import ClaimPayload
from common.tool_results import DocumentList
from verification_learning.integrity_platform import canonical_json


def test_document_ids_preserve_backend_namespaces():
    assert len(DocumentList.model_validate({'documents': [
        {'doc_id': 'CON-GS-B', 'kind': 'contract'}, {'doc_id': 'POL-10423', 'kind': 'policy'}
    ]}).documents) == 2


def test_review_recomputes_from_sources_and_never_auto_approves():
    from hashlib import sha256
    claim = ClaimPayload(id='CLM-T', payer_id='PAY-T', patient_id='PAT-T',
        submitted_at='2026-01-01T00:00:00Z', as_of=date(2026, 1, 1),
        lines=[{'id': 'LINE-T', 'cpt': '80053', 'units': 1, 'charge': '100',
                'contract_rate': '100', 'paid': '60', 'patient_responsibility': '0'}])
    ref = 'CON-T#p1:0-4'
    finding = {'finding_id': 'F-T', 'claim_line_id': 'LINE-T', 'kind': 'underpayment',
               'amount_usd': '40', 'evidence_refs': [ref], 'policy_refs': [],
               'workings': {'content_hashes': {ref: sha256(b'rate').hexdigest()}}}
    result = {'findings': [finding], 'proposal': {'proposal_id': 'P-T', 'case_id': 'CASE-T',
        'action': 'payment_dispute', 'claim_line_ids': ['LINE-T'], 'expected_recovery_usd': '40',
        'finding_ids': ['F-T'], 'draft': {'content': ref}, 'filing_deadline': '2027-01-01'}}
    docs = [{'doc_id': 'CON-T', 'kind': 'contract', 'text': 'rate'}]
    reviewed = review_result(result, claim, docs)
    assert reviewed['reviews'][0]['verification']['verdict'] == 'needs_review'
    bad = deepcopy(result)
    bad['findings'][0]['amount_usd'] = '400'
    bad['proposal']['expected_recovery_usd'] = '400'
    assert review_result(bad, claim, docs)['reviews'][0]['verification']['verdict'] == 'rejected'
    tampered = deepcopy(docs)
    tampered[0]['text'] = 'fake'
    assert review_result(result, claim, tampered)['reviews'][0]['verification']['verdict'] == 'rejected'
    assert digest(reviewed) == digest(__import__('json').loads(canonical_json(reviewed)))
    bad['errors'] = [{'detail': 'failed'}]
    with pytest.raises(ValueError):
        review_result(bad, claim, docs)


@pytest.mark.asyncio
async def test_remittance_adapter_keeps_decimal_dollars_exact():
    from types import SimpleNamespace

    import httpx

    from common.tools import ClaimsAPI

    claim = {'id': 'CLM-T', 'payer_id': 'PAY-T', 'lines': [
        {'id': 'LINE-T', 'paid': '61.88', 'patient_responsibility': '0'}]}
    remit = {'claim_id': 'CLM-T', 'lines': [
        {'claim_line_id': 'LINE-T', 'paid': '61.88', 'patient_responsibility': '0'}]}
    async def respond(request):
        return httpx.Response(200, json=remit if request.url.path.endswith('/remits') else claim)
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        env = SimpleNamespace(claim_id='CLM-T', subject={'claim_line_ids': ['LINE-T']})
        api = ClaimsAPI('audit', http)
        assert (await api.reconcile_remittance(env))['discrepancies'] == []
        remit['lines'][0]['paid'] = '60.00'
        change = (await api.reconcile_remittance(env))['discrepancies'][0]
        assert change['expected'] == '61.88' and change['actual'] == '60'


def test_benchmark_gate_rejects_regressions_and_invalid_metrics():
    from verification_learning.persistence import benchmark_gate
    base = {'target_errors': 3, 'precision': .98, 'false_appeal_rate': .02}
    assert benchmark_gate(base, {**base, 'target_errors': 2})
    assert not benchmark_gate(base, {**base, 'target_errors': 2, 'false_appeal_rate': .03})
    with pytest.raises(ValueError):
        benchmark_gate(base, {**base, 'precision': float('nan')})


@pytest.mark.asyncio
async def test_postgres_review_audit_learning_and_publication():
    import difflib
    import os
    from pathlib import Path
    from uuid import uuid4

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.api.verification import get_verification, memories, verify_case
    from app.core.config import Settings
    from app.db.session import build_engine
    from app.models.claims import Case, Claim, RoutingOutbox
    from verification_learning.persistence import audit_status, publish_instructions

    os.environ['CLAIMFORGE_REVIEW_TRANSPORT'] = 'local'
    if os.getenv('CLAIMFORGE_INTEGRATION_TESTS') != '1':
        pytest.skip('Requires a migrated disposable PostgreSQL stack')
    engine = build_engine(Settings())
    key = uuid4().hex
    cid, case_id, line_id = 'CLM-' + key, 'CASE-' + key, 'LINE-' + key
    claim = ClaimPayload(id=cid, payer_id='PAY-VERIFY', patient_id='SYN-' + key,
        submitted_at='2026-01-01T00:00:00Z', as_of=date(2026, 1, 1),
        lines=[{'id': line_id, 'cpt': '80053', 'units': 1, 'charge': '100',
                'contract_rate': '100', 'paid': '60', 'patient_responsibility': '0'}])
    result = {'findings': [{'finding_id': 'F-' + key, 'claim_line_id': line_id,
                           'kind': 'underpayment', 'amount_usd': '400'}],
              'proposal': {'proposal_id': 'P-' + key, 'case_id': case_id, 'action': 'payment_dispute',
                           'claim_line_ids': [line_id], 'finding_ids': ['F-' + key],
                           'expected_recovery_usd': '400', 'filing_deadline': '2027-01-01'}}
    snapshot = {'id': key, 'contextId': case_id, 'artifacts': [
        {'name': 'claim-investigation-result', 'parts': [{'data': result}]}]}
    try:
        async with async_sessionmaker(engine)() as session, session.begin():
            session.add(Claim(id=cid, payer_id=claim.payer_id, patient_id=claim.patient_id,
                              submitted_at=claim.submitted_at, status='paid', payload=claim.model_dump(mode='json')))
            await session.flush()
            session.add(Case(id=case_id, claim_id=cid, dollars_at_risk=40))
            await session.flush()
            session.add(RoutingOutbox(id=key, case_id=case_id, task_id=key, delivered=True,
                                     transport='a2a', completed=True, task_state='TASK_STATE_COMPLETED',
                                     task_snapshot=snapshot))
        async with async_sessionmaker(engine)() as session, session.begin():
            first = await verify_case(session, case_id)
            assert first == await verify_case(session, case_id)
            assert first['reviews'][0]['verification']['verdict'] == 'rejected'
            assert (await get_verification(case_id, session))['integrity_ok']
            assert (await audit_status(session, case_id))['events'] == 1
            assert (await memories(session, 'audit', payer_id=claim.payer_id, cpt='80053'))['memories']
            assert not (await memories(session, 'audit', payer_id='different', cpt='80053'))['memories']
            await session.execute(text("UPDATE ops.audit_event SET event='{}'::jsonb WHERE case_id=:case"), {'case': case_id})
            assert not (await audit_status(session, case_id))['integrity_ok']
            # Roll back the deliberate corruption; review was tested within this transaction.
            await session.rollback()
        async with async_sessionmaker(engine)() as session, session.begin():
            original = Path('agents/audit/instructions.md').read_text()
            # Use a fresh baseline only; don't depend on prior active test publications.
            prior = (await session.execute(text("SELECT instructions FROM ops.instruction_version WHERE agent='audit' ORDER BY version DESC LIMIT 1"))).scalar_one_or_none()
            original = prior or original
            candidate = original + '\nPrefer tool: recompute_line\n'
            patch = ''.join(difflib.unified_diff(original.splitlines(True), candidate.splitlines(True),
                        fromfile='a/agents/audit/instructions.md', tofile='b/agents/audit/instructions.md'))
            base = {'target_errors': 3, 'precision': .98, 'false_appeal_rate': .02}
            args = dict(agent='audit', patch=patch, baseline=base, candidate_metrics={**base, 'target_errors': 2},
                        run_id=key, reason='isolated integration test')
            published = await publish_instructions(session, **args)
            assert published['accepted']
            assert published == await publish_instructions(session, **args)
            assert not (await publish_instructions(session, **{**args, 'run_id': key + '-reject',
                'patch': ''.join(difflib.unified_diff(candidate.splitlines(True), (candidate+'\n').splitlines(True),
                        fromfile='a/agents/audit/instructions.md', tofile='b/agents/audit/instructions.md')),
                'candidate_metrics': {**base, 'target_errors': 2, 'false_appeal_rate': .03}}))['accepted']
            await session.rollback()
    finally:
        await engine.dispose()
