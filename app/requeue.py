"""Send a blocked or rejected case back for one fresh investigation.

A new routing version gives the agents a new idempotency key, so the previous (cached) result is
never silently reused. Cases that already have a human review are never touched.
"""
import re

from sqlalchemy import text

RETRYABLE = {'verification_blocked', 'verification_rejected', 'failed'}


async def requeue_case(session, case_id):
    case = (await session.execute(text('SELECT id,status FROM ops.case WHERE id=:id FOR UPDATE'),
                                  {'id': case_id})).mappings().first()
    if not case:
        raise LookupError('Case not found')
    if case['status'] not in RETRYABLE:
        raise ValueError(f"Only blocked, rejected or failed cases can be retried (this one is {case['status']})")
    if await session.scalar(text('SELECT count(*) FROM ops.proposal_review WHERE case_id=:id'), {'id': case_id}):
        raise ValueError('A human review already exists for this case')
    row = (await session.execute(text('SELECT id FROM ops.routing_outbox WHERE case_id=:id FOR UPDATE'),
                                 {'id': case_id})).mappings().first()
    base, version = row['id'].rsplit(':', 1)
    match = re.fullmatch(r'(.*)-r(\d+)', version)
    attempt = int(match[2]) + 1 if match else 1
    if attempt > 3:
        raise ValueError('Retry limit reached; investigate this case manually')
    new_id = f"{base}:{match[1] if match else version}-r{attempt}"
    await session.execute(text("""UPDATE ops.routing_outbox SET id=:new, delivered=false, completed=false,
        task_id=NULL, task_state=NULL, task_snapshot=NULL, transport=NULL, attempts=0, retry_at=NULL,
        last_error=NULL, polled_at=NULL WHERE case_id=:case"""), {'new': new_id, 'case': case_id})
    await session.execute(text("UPDATE ops.case SET status='queued' WHERE id=:id"), {'id': case_id})
    return {'case_id': case_id, 'routing_id': new_id}
