"""Operator-only evaluation against the answer key (PRD section 14).

The key lives in the answer_key schema and is read only here and by the payer simulator.
Agent tools never query it, so labels cannot leak into investigations.
"""
from decimal import Decimal

from sqlalchemy import text

OUTBOUND = {'appeal', 'corrected_claim', 'payment_dispute', 'bill_secondary'}
# The PRD accepts either route for these scenarios.
ALTERNATE = {'S-01': {'appeal', 'corrected_claim'}, 'S-04': {'corrected_claim', 'appeal'}}
QUIET = {'accept_denial', 'no_action'}
# Case statuses where the agents correctly declined to propose any outbound action.
NO_PROPOSAL_STATUSES = {'no_action_needed', 'awaiting_remittance', 'needs_manual_review', 'denial_accepted'}


def acceptable(label, action):
    return action in ({label['expected_action']} | ALTERNATE.get(label['scenario_code'], set()))


def matched_amount(labels, reviews):
    """Recovery the simulated payer would grant: only answer-key lines, only an acceptable action."""
    by_line = {r['claim_line_id']: r for r in labels}
    remaining = {line: Decimal(r['expected_recovery']) for line, r in by_line.items()}
    total = Decimal(0)
    for item in reviews:
        proposal = item['proposal']
        budget = max(Decimal(0), Decimal(str(proposal['expected_recovery_usd'])))
        for line in proposal.get('claim_line_ids', []):
            label = by_line.get(line)
            if not label or not acceptable(label, proposal.get('action')):
                continue
            amount = min(remaining.get(line, Decimal(0)), budget)
            remaining[line] -= amount
            budget -= amount
            total += amount
    return total


async def payer_recovery(session, claim_id, reviews):
    labels = (await session.execute(
        text('SELECT * FROM answer_key.planted_issue WHERE claim_id=:id'), {'id': claim_id})).mappings().all()
    return matched_amount(labels, reviews)


def proposals_of(snapshot):
    artifacts = {a.get('name'): a.get('parts', [{}])[0].get('data', {}) for a in (snapshot or {}).get('artifacts', [])}
    plan = artifacts.get('claim-resolution-plan', {}).get('proposals')
    result = artifacts.get('claim-investigation-result', {})
    return [{'proposal': p} for p in (plan or ([result['proposal']] if result.get('proposal') else []))]


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


async def evaluate_database(session):
    from sim.extended import VERSION
    # Earlier generator versions had incomplete evidence, so only the current dataset is scored.
    labels = (await session.execute(text('SELECT * FROM answer_key.planted_issue WHERE claim_id LIKE :p'),
                                    {'p': f'CLM-{VERSION}-%'})).mappings().all()
    keys = {}
    for row in labels:
        keys.setdefault(row['claim_id'], []).append(row)
    positive = {cid for cid, rows in keys.items() if any(r['expected_action'] in OUTBOUND for r in rows)}
    cases = (await session.execute(text('''SELECT c.id,c.claim_id,c.status,r.task_snapshot,r.task_state
        FROM ops.case c LEFT JOIN ops.routing_outbox r ON r.case_id=c.id'''))).mappings().all()
    labeled = [c for c in cases if c['claim_id'] in keys]
    flagged = {c['claim_id'] for c in labeled}
    detected = flagged & positive
    investigated = [c for c in labeled if c['task_state'] == 'TASK_STATE_COMPLETED']
    lines = correct = false_appeals = quiet_lines = 0
    identified = Decimal(0)
    for case in investigated:
        by_line = {r['claim_line_id']: r for r in keys[case['claim_id']]}
        proposals = proposals_of(case['task_snapshot'])
        identified += matched_amount(keys[case['claim_id']].copy(), proposals)
        covered = set()
        for item in proposals:
            for line in item['proposal'].get('claim_line_ids', []):
                label = by_line.get(line)
                if not label:
                    continue
                covered.add(line)
                lines += 1
                action = item['proposal']['action']
                correct += int(acceptable(label, action) or (label['expected_action'] == 'no_action'
                                                              and action in QUIET | {'escalate'}))
                if label['expected_action'] in QUIET:
                    quiet_lines += 1
                    false_appeals += int(action in OUTBOUND)
        # Lines with no proposal are right when the key expects no outbound work.
        for line, label in by_line.items():
            if line not in covered and label['expected_action'] in QUIET and case['status'] in NO_PROPOSAL_STATUSES:
                lines += 1
                correct += 1
                quiet_lines += 1
    recovered = await session.scalar(text(
        "SELECT COALESCE(SUM((payload->>'recovered_cents')::bigint),0) FROM ops.payer_decision"))
    statuses = {}
    for case in labeled:
        statuses[case['status']] = statuses.get(case['status'], 0) + 1
    return {'planted_claims': len(positive), 'detected_claims': len(detected),
            'flagged_claims': len(flagged),
            'precision': ratio(len(detected), len(flagged)), 'recall': ratio(len(detected), len(positive)),
            'investigated_cases': len(investigated), 'evaluated_lines': lines,
            'correct_action_rate': ratio(correct, lines),
            'false_appeals': false_appeals, 'false_appeal_rate': ratio(false_appeals, quiet_lines),
            'identified_cents': int(identified * 100),
            'expected_recovery_cents': int(sum((Decimal(r['expected_recovery']) for r in labels), Decimal(0)) * 100),
            'recovered_cents': recovered, 'case_statuses': statuses}
