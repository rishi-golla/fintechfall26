"""PostgreSQL adapters for Person 3's audit and instruction publication contracts."""
import hashlib
import math
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import text

from verification_learning.integrity_platform import apply_instruction_patch, canonical_json

AGENTS = {'coverage', 'audit', 'evidence', 'resolution'}


def hash_event(previous, event):
    return hashlib.sha256((previous + canonical_json(event)).encode()).hexdigest()


async def append_audit(session, case_id, event_id, event):
    await session.execute(text('SELECT pg_advisory_xact_lock(hashtext(:key))'), {'key': 'audit:' + case_id})
    existing = (await session.execute(text('SELECT event FROM ops.audit_event WHERE event_id=:id'),
                                      {'id': event_id})).scalar_one_or_none()
    if existing:
        if existing['data'] != event:
            raise ValueError('Audit replay changed event data')
        return
    previous = (await session.execute(text('''SELECT sequence, hash FROM ops.audit_event
        WHERE case_id=:case ORDER BY sequence DESC LIMIT 1'''), {'case': case_id})).mappings().first()
    seq, prev = (previous['sequence'] + 1, previous['hash']) if previous else (1, '')
    fields = {'event_id': event_id, 'case_id': case_id, 'ts': datetime.now(UTC).isoformat(), 'data': event}
    await session.execute(text('''INSERT INTO ops.audit_event(case_id,sequence,event_id,event,prev_hash,hash)
        VALUES (:case,:seq,:id,CAST(:event AS jsonb),:prev,:hash)'''),
        {'case': case_id, 'seq': seq, 'id': event_id, 'event': canonical_json(fields),
         'prev': prev, 'hash': hash_event(prev, fields)})


async def audit_status(session, case_id):
    rows = (await session.execute(text('SELECT * FROM ops.audit_event WHERE case_id=:case ORDER BY sequence'),
                                  {'case': case_id})).mappings().all()
    previous = ''
    for sequence, row in enumerate(rows, 1):
        if (row['sequence'] != sequence or row['prev_hash'] != previous
                or row['hash'] != hash_event(previous, row['event'])):
            return {'integrity_ok': False, 'events': len(rows), 'failed_sequence': sequence}
        previous = row['hash']
    return {'integrity_ok': True, 'events': len(rows), 'head_hash': previous}


def benchmark_gate(baseline, candidate):
    for metrics in (baseline, candidate):
        for key in ('target_errors', 'precision', 'false_appeal_rate'):
            if not isinstance(metrics.get(key), (int, float)) or not math.isfinite(metrics[key]):
                raise ValueError('Benchmark metrics must be finite numbers')
        if metrics['target_errors'] < 0 or any(not 0 <= metrics[k] <= 1 for k in ('precision', 'false_appeal_rate')):
            raise ValueError('Benchmark metrics are outside their valid range')
    return (candidate['target_errors'] < baseline['target_errors']
            and candidate['precision'] >= baseline['precision'] - .01
            and candidate['false_appeal_rate'] <= baseline['false_appeal_rate'])


async def publish_instructions(session, agent, patch, baseline, candidate_metrics, run_id, reason):
    """Explicit operator publication; supplied benchmark evidence is recorded, not invented."""
    if agent not in AGENTS or not run_id or not reason:
        raise ValueError('Known agent, run id, and reason are required')
    accepted = benchmark_gate(baseline, candidate_metrics)
    evidence = {'agent': agent, 'patch': patch, 'baseline': baseline, 'candidate_metrics': candidate_metrics,
                'reason': reason}
    await session.execute(text('SELECT pg_advisory_xact_lock(hashtext(:key))'), {'key': 'instructions:' + agent})
    old = (await session.execute(text('SELECT payload FROM ops.learning_benchmark WHERE run_id=:id'),
                                 {'id': run_id})).scalar_one_or_none()
    if old:
        if old['evidence'] != evidence:
            raise ValueError('Benchmark run id was already used for different evidence')
        return old
    active = (await session.execute(text('''SELECT version,instructions FROM ops.instruction_version
        WHERE agent=:agent ORDER BY version DESC LIMIT 1'''), {'agent': agent})).mappings().first()
    version = active['version'] if active else 1
    instructions = active['instructions'] if active else (
        Path(__file__).resolve().parents[1] / 'agents' / agent / 'instructions.md').read_text()
    candidate = apply_instruction_patch(instructions, patch, agent=agent)
    if accepted:
        version += 1
        await session.execute(text('''INSERT INTO ops.instruction_version(agent,version,instructions,run_id)
            VALUES (:agent,:version,:instructions,:run)'''),
            {'agent': agent, 'version': version, 'instructions': candidate, 'run': run_id})
    result = {'accepted': accepted, 'version': version, 'run_id': run_id, 'evidence': evidence}
    await session.execute(text('INSERT INTO ops.learning_benchmark(run_id,payload) VALUES (:id,CAST(:payload AS jsonb))'),
                          {'id': run_id, 'payload': canonical_json(result)})
    await append_audit(session, 'learning:' + agent, 'benchmark:' + run_id, result)
    return result
