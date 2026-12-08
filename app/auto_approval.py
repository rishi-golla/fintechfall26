"""Approval by exception: clean, low-value proposals go to the payer without waiting for a person.

A case is submitted automatically only when every proposal was independently verified, the money at
stake is under the limit, the filing window is open and the case was not picked for the random
quality sample. Everything else stays in the review queue with the reason recorded.
"""
import hashlib
import json
import os
from datetime import date
from decimal import Decimal

from sqlalchemy import text

ACTOR = 'auto-approval'


def limit_usd():
    return Decimal(os.getenv('CLAIMFORGE_AUTO_SUBMIT_MAX_USD', '1000'))


def sampled(case_id):
    """A stable share of otherwise clean cases still goes to a person, so silent errors get caught."""
    rate = float(os.getenv('CLAIMFORGE_AUTO_SUBMIT_SAMPLE', '0.05'))
    return int(hashlib.sha256(case_id.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF < rate


def route(case_id, at_risk, reviews, claim_payload):
    """Return (submit_automatically, reason a person would want to read)."""
    if os.getenv('CLAIMFORGE_AUTO_SUBMIT', '1') != '1':
        return False, 'Automatic submission is switched off.'
    if not reviews or any(r['verification']['verdict'] != 'verified' for r in reviews):
        return False, 'Independent verification raised something for a person to check.'
    stake = max(Decimal(str(at_risk)), sum(Decimal(str(r['proposal']['expected_recovery_usd'])) for r in reviews))
    if stake > limit_usd():
        return False, f'${stake:,.2f} is above the ${limit_usd():,.0f} automatic limit.'
    deadline = claim_payload.get('filing_deadline')
    if deadline and deadline < claim_payload.get('as_of', date.today().isoformat()):
        return False, 'The filing window has closed.'
    if sampled(case_id):
        return False, 'Picked for the random quality sample.'
    return True, f'All checks passed and ${stake:,.2f} is within the ${limit_usd():,.0f} automatic limit.'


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
