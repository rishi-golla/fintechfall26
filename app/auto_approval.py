"""Automatic submission: there is no human approval step.

A case is sent to the payer as soon as every proposal passes independent verification and the filing
window is open. Anything else is closed without being sent, with the reason recorded.
"""
import json
from datetime import date
from decimal import Decimal

from sqlalchemy import text

ACTOR = 'auto-approval'


def route(reviews, claim_payload):
    """Return (submit, reason shown on the case)."""
    if not reviews or any(r['verification']['verdict'] != 'verified' for r in reviews):
        return False, 'The proposal did not pass independent verification.'
    deadline = claim_payload.get('filing_deadline')
    if deadline and deadline < claim_payload.get('as_of', date.today().isoformat()):
        return False, 'The filing window has closed.'
    return True, 'All independent checks passed.'


async def submit(session, case, proposal_id, reviews, reason):
    """Record the approval, the simulated payer decision and the audit trail in the caller's transaction."""
    from app.demo_evaluation import payer_recovery
    from verification_learning.persistence import append_audit
    expected = await payer_recovery(session, case.claim_id, reviews)
    outcome = {'outcome': 'overturned' if expected > 0 else 'upheld',
               'recovered_cents': int(Decimal(str(expected)) * 100), 'synthetic': True}
    await session.execute(text("""UPDATE ops.proposal_review SET status='closed', analyst=:actor, approved_by=:actor,
        note=:note, version=version+1, updated_at=now() WHERE id=:id"""), {'actor': ACTOR, 'note': reason, 'id': proposal_id})
    for action in ('approve', 'submit'):
        await session.execute(text('INSERT INTO ops.review_event(proposal_id,actor,action,note) VALUES(:id,:actor,:action,:note)'),
                              {'id': proposal_id, 'actor': ACTOR, 'action': action, 'note': reason})
    await session.execute(text("""INSERT INTO ops.payer_decision(proposal_id,case_id,payload)
        VALUES(:id,:case,CAST(:payload AS jsonb)) ON CONFLICT(proposal_id) DO NOTHING"""),
        {'id': proposal_id, 'case': case.id, 'payload': json.dumps(outcome)})
    case.status = 'closed'
    await append_audit(session, case.id, f'review:{proposal_id}:auto', {'actor': ACTOR, 'action': 'submit',
                                                                        'status': 'closed', 'note': reason})
    print(json.dumps({'event': 'payer_decision_recorded', 'case_id': case.id, 'status': 'closed', 'actor': ACTOR}), flush=True)
    return outcome
