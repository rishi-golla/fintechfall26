"""Dashboard projections over the shared PostgreSQL claims and review tables."""
import os
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select, text

from app.claim_form import build_form
from app.api.claims import Session, case as case_detail
from app.models.claims import Case, Claim, RoutingOutbox, ScreenResult

router = APIRouter(prefix='/workspace')


def cents(value):
    return int(Decimal(str(value)) * 100)


# What a person needs to know about a case, derived only from recorded status.
STAGES = {
    'queued': ('queued', 'Queued'),
    'investigating': ('investigating', 'Investigating'), 'proposed': ('investigating', 'Verifying'),
    'paid': ('paid', 'Paid'), 'closed': ('closed', 'Closed, nothing recovered'),
    'rejected': ('rejected', 'Rejected'), 'verification_rejected': ('rejected', 'Not submitted'),
    # Statuses left in older databases by the former approval step.
    'needs_review': ('rejected', 'Not submitted'), 'pending': ('rejected', 'Not submitted'),
    'needs_manager': ('rejected', 'Not submitted'), 'approved': ('rejected', 'Not submitted'),
    'verification_blocked': ('blocked', 'Blocked'), 'failed': ('blocked', 'Investigation failed'),
    'awaiting_documentation': ('waiting', 'Awaiting documentation'), 'awaiting_remittance': ('waiting', 'Awaiting remittance'),
    'needs_manual_review': ('closed', 'Closed, denial accepted'),
    'denial_accepted': ('closed', 'Closed, denial accepted'), 'no_action_needed': ('no_action', 'No action needed'),
}


def stage_of(status, recovered_cents=0):
    if status == 'closed' and recovered_cents:
        status = 'paid'
    return STAGES.get(status, ('investigating', status.replace('_', ' ')))


def projection(case, claim, screening):
    findings = (screening.findings if screening else [])
    stage, label = stage_of(case.status)
    return {'case_id': case.id, 'claim_id': claim.id, 'payer': claim.payer_id, 'stage': stage, 'stage_label': label,
            'priority': f'P{case.priority}', 'status': case.status, 'risk_cents': cents(case.dollars_at_risk),
            'deadline': claim.payload.get('filing_deadline'), 'reasons': sorted({r['rule'] for r in findings})}


@router.get('/cases')
async def cases(session: Session, payer: str = '', priority: str = '', cursor: str = '',
                page: int | None = Query(None, ge=1),
                sort: str = Query('priority', pattern='^(priority|risk|latest)$'), limit: int = Query(25, ge=1, le=200),
                cpt: str = '', carc: str = '', reason: str = '', routing: str = '', stage: str = '',
                min_cents: int | None = None, max_cents: int | None = None, due_by: date | None = None,
                q: str = ''):
    query = select(Case, Claim, ScreenResult, RoutingOutbox).join(Claim, Claim.id == Case.claim_id).join(
        ScreenResult, ScreenResult.claim_id == Claim.id).outerjoin(RoutingOutbox, RoutingOutbox.case_id == Case.id)
    if payer:
        query = query.where(Claim.payer_id == payer)
    if q.strip():
        # Free-text search over the visible identifiers.
        term = q.strip().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        query = query.where(or_(Case.id.ilike(f'%{term}%', escape='\\'),
                                Claim.id.ilike(f'%{term}%', escape='\\')))
    if priority:
        if priority not in {'P0', 'P1'}:
            raise HTTPException(422, 'Unknown priority')
        query = query.where(Case.priority == int(priority[1:]))
    if min_cents is not None:
        query = query.where(Case.dollars_at_risk >= Decimal(min_cents) / 100)
    if max_cents is not None:
        query = query.where(Case.dollars_at_risk <= Decimal(max_cents) / 100)
    if due_by:
        query = query.where(Claim.payload['filing_deadline'].astext <= due_by.isoformat())
    for field, value in [('cpt', cpt), ('carc', carc)]:
        if value:
            query = query.where(Claim.payload.contains({'lines': [{field: value.strip().upper()}]}))
    if reason:
        query = query.where(ScreenResult.findings.contains([{'rule': reason.upper()}]))
    if routing:
        if routing not in {'queued', 'assigned'}:
            raise HTTPException(422, 'Unknown routing status')
        query = query.where(RoutingOutbox.task_id.is_(None) if routing == 'queued' else RoutingOutbox.task_id.is_not(None))
    if stage:
        # One stage or a comma-separated group of stages (a queue tab).
        stages = set(stage.split(','))
        if not stages <= {v[0] for v in STAGES.values()}:
            raise HTTPException(422, 'Unknown stage')
        paid_ids = select(text('case_id')).select_from(text('ops.payer_decision')).where(
            text("(payload->>'recovered_cents')::bigint > 0"))
        wanted = [k for k, v in STAGES.items() if v[0] in stages - {'paid', 'closed'}]
        conditions = [Case.status.in_(wanted)] if wanted else []
        if 'paid' in stages:
            conditions.append(Case.id.in_(paid_ids))
        if 'closed' in stages:
            conditions.append(and_(Case.status == 'closed', Case.id.notin_(paid_ids)))
        query = query.where(or_(*conditions))
    if page is not None and cursor:
        raise HTTPException(422, 'Use either page or cursor, not both')
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    total_pages = (total + limit - 1) // limit
    current_page = min(page or 1, max(1, total_pages))
    from sqlalchemy import tuple_
    orderings = {'priority': (Case.priority, -Case.score, Case.id), 'risk': (-Case.dollars_at_risk, Case.id),
                 'latest': (-func.extract('epoch', Case.created_at), Case.id)}
    ordering = orderings[sort]
    if cursor:
        previous = await session.get(Case, cursor)
        if not previous:
            raise HTTPException(422, 'Invalid cursor')
        values = {'priority': (previous.priority, -previous.score, previous.id), 'risk': (-previous.dollars_at_risk, previous.id),
                  'latest': (-Decimal(str(previous.created_at.timestamp())), previous.id)}[sort]
        query = query.where(tuple_(*ordering) > values)
    if page is not None:
        query = query.offset((current_page - 1) * limit)
    rows = (await session.execute(query.order_by(*ordering).limit(limit + 1))).all()
    items = [projection(c, cl, s) for c, cl, s, _ in rows[:limit]]
    paid = set((await session.execute(text(
        "SELECT case_id FROM ops.payer_decision WHERE (payload->>'recovered_cents')::bigint > 0"))).scalars())
    for item in items:
        if item['case_id'] in paid:
            item['stage'], item['stage_label'] = stage_of('closed', 1)
    return {'items': items, 'next_cursor': items[-1]['case_id'] if len(rows) > limit else None,
            'page': current_page if not cursor else None, 'total': total, 'total_pages': total_pages}


@router.get('/cases/{case_id}')
async def detail(case_id: str, session: Session):
    case = await session.get(Case, case_id)
    if not case:
        raise HTTPException(404, 'Case not found')
    claim = await session.get(Claim, case.claim_id)
    screening = await session.get(ScreenResult, claim.id)
    result = projection(case, claim, screening)
    outbox = await session.scalar(select(RoutingOutbox).where(RoutingOutbox.case_id == case_id))
    recovered = await session.scalar(text("SELECT COALESCE(SUM((payload->>'recovered_cents')::bigint),0) FROM ops.payer_decision WHERE case_id=:id"), {'id': case_id})
    result['stage'], result['stage_label'] = stage_of(case.status, recovered)
    result['recovered_cents'] = recovered
    result['note'] = outbox.last_error if outbox else None
    result['retryable'] = case.status in {'verification_blocked', 'verification_rejected', 'failed'}
    result['reasons'] = [{'rule': f['rule'], 'line_id': f.get('line_id', f.get('claim_line_id', '')),
                          'cents': cents(f.get('amount_usd', '0')), 'evidence_refs': f.get('evidence_refs', [])}
                         for f in screening.findings]
    return result


@router.get('/claims/{claim_id}')
async def claim_detail(claim_id: str, session: Session):
    claim = await session.get(Claim, claim_id)
    if not claim:
        raise HTTPException(404, 'Claim not found')
    data = claim.payload
    return {'id':claim.id, 'patient_id':claim.patient_id, 'payer': claim.payer_id, 'deadline': data.get('filing_deadline'),
            'dos': data.get('service_date') or data['submitted_at'][:10],
            'lines': [{**line, 'rate': cents(line['contract_rate']),
                       'patient': cents(line['patient_responsibility']),
                       'paid': None if line['paid'] is None else cents(line['paid'])} for line in data['lines']]}


@router.get('/claims/{claim_id}/form')
async def claim_form(claim_id: str, session: Session):
    claim = await session.get(Claim, claim_id)
    if not claim:
        raise HTTPException(404, 'Claim not found')
    return build_form(claim.id, claim.payer_id, claim.patient_id, claim.payload)


@router.get('/claims/{claim_id}/documents')
async def claim_documents(claim_id: str, session: Session):
    from app.models.claims import Document
    rows = (await session.scalars(select(Document).where(Document.claim_id == claim_id).order_by(Document.kind, Document.id))).all()
    if not rows:
        if not await session.get(Claim, claim_id):
            raise HTTPException(404, 'Claim not found')
    return {'documents': [{'doc_id': r.id, 'kind': r.kind, 'text': r.text} for r in rows]}


@router.get('/overview')
async def overview(session: Session):
    open_risk = await session.scalar(select(func.coalesce(func.sum(Case.dollars_at_risk), 0)).where(
        Case.status.notin_(['closed', 'rejected', 'no_action_needed'])))
    recovered = await session.scalar(text("SELECT COALESCE(SUM((payload->>'recovered_cents')::bigint),0) FROM ops.payer_decision"))
    rows = (await session.execute(text("""SELECT c.status, COALESCE(d.recovered,0) AS recovered, count(*) AS n,
        SUM(c.dollars_at_risk) AS dollars
        FROM ops.case c LEFT JOIN (SELECT case_id, SUM((payload->>'recovered_cents')::bigint) AS recovered
        FROM ops.payer_decision GROUP BY case_id) d ON d.case_id=c.id GROUP BY 1,2"""))).mappings().all()
    stages, stage_cents = {}, {}
    for row in rows:
        key = stage_of(row['status'], row['recovered'])[0]
        stages[key] = stages.get(key, 0) + row['n']
        stage_cents[key] = stage_cents.get(key, 0) + cents(row['dollars'])
    return {'claims': await session.scalar(select(func.count()).select_from(Claim)),
            'cases': await session.scalar(select(func.count()).select_from(Case)),
            'risk_cents': cents(open_risk), 'stages': stages, 'stage_cents': stage_cents,
            'urgent': await session.scalar(select(func.count()).select_from(Case).where(Case.priority == 0)),
            'recovered_cents': recovered}


def held_reason(reason):
    """Short label for why the checks held a case back, from the recorded routing reason."""
    if 'window' in reason:
        return 'Filing window closed'
    if 'verification' in reason:
        return 'Failed verification'
    return 'Could not be verified'


@router.get('/insights')
async def insights(session: Session):
    """Home page breakdowns: recovery over time, where open dollars sit and the latest payer decisions."""
    decisions = (await session.execute(text("""SELECT d.case_id, d.created_at, (d.payload->>'recovered_cents')::bigint AS recovered,
        d.payload->>'outcome' AS outcome, cl.payer_id, p.analyst FROM ops.payer_decision d
        JOIN ops.case c ON c.id=d.case_id JOIN core.claim cl ON cl.id=c.claim_id
        JOIN ops.proposal_review p ON p.id=d.proposal_id ORDER BY d.created_at"""))).mappings().all()
    total, series = 0, []
    for row in decisions:
        total += row['recovered']
        series.append({'at': row['created_at'], 'cents': total})
    step = max(1, len(series) // 60)
    wins = sum(row['recovered'] > 0 for row in decisions)
    now, week_ago = datetime.now(UTC), datetime.now(UTC) - timedelta(days=7)
    aware = lambda at: at if at.tzinfo else at.replace(tzinfo=UTC)
    this_week = sum(r['recovered'] for r in decisions if aware(r['created_at']) >= week_ago)
    last_week = sum(r['recovered'] for r in decisions if week_ago - timedelta(days=7) <= aware(r['created_at']) < week_ago)
    expiring = (await session.execute(text("""SELECT COALESCE(SUM(c.dollars_at_risk),0) AS dollars, count(*) AS cases
        FROM ops.case c JOIN core.claim cl ON cl.id=c.claim_id
        WHERE c.status NOT IN ('closed','rejected','no_action_needed','verification_rejected','denial_accepted')
          AND cl.payload->>'filing_deadline' <= :by"""),
        {'by': (date.today() + timedelta(days=7)).isoformat()})).mappings().one()
    attention = (await session.execute(text("""SELECT c.id, c.dollars_at_risk, cl.payer_id, cl.payload,
        s.findings, v.payload->'routing'->>'reason' AS why
        FROM ops.case c JOIN core.claim cl ON cl.id=c.claim_id
        JOIN ops.screen_result s ON s.claim_id=cl.id
        LEFT JOIN ops.verification v ON v.case_id=c.id
        WHERE c.status IN ('verification_rejected','verification_blocked')
        ORDER BY cl.payload->>'filing_deadline' NULLS LAST, c.dollars_at_risk DESC LIMIT 8"""))).mappings().all()
    held = []
    for row in attention:
        payload = row['payload'] or {}
        findings = row['findings'] or []
        first = findings[0] if findings else {}
        lines = {line.get('id'): line for line in payload.get('lines', [])}
        line = lines.get(first.get('line_id')) or next(iter(lines.values()), {})
        held.append({'case_id': row['id'], 'payer': row['payer_id'], 'reason': first.get('rule'),
                          'cpt': line.get('cpt'), 'why': held_reason(row['why'] or ''),
                          'deadline': payload.get('filing_deadline'), 'cents': cents(row['dollars_at_risk'])})
    payers = (await session.execute(text("""SELECT cl.payer_id, COALESCE(SUM(c.dollars_at_risk), 0) AS dollars, count(*) AS cases
        FROM ops.case c JOIN core.claim cl ON cl.id=c.claim_id
        WHERE c.status NOT IN ('closed','rejected','no_action_needed','verification_rejected','denial_accepted') GROUP BY 1 ORDER BY 2 DESC"""))).mappings().all()
    reasons = (await session.execute(text("""SELECT f->>'rule' AS rule, count(DISTINCT c.id) AS cases
        FROM ops.case c JOIN ops.screen_result s ON s.claim_id=c.claim_id, jsonb_array_elements(s.findings) f
        WHERE c.status NOT IN ('closed','rejected','no_action_needed','verification_rejected','denial_accepted') GROUP BY 1 ORDER BY 2 DESC LIMIT 5"""))).mappings().all()
    return {'recovered_series': series[::step] + (series[-1:] if (len(series) - 1) % step else []),
            'decisions': len(decisions), 'wins': wins, 'automatic': sum(row['analyst'] == 'auto-approval' for row in decisions),
            'expiring': {'cents': cents(expiring['dollars']), 'cases': expiring['cases']},
            'week': {'cents': this_week, 'previous_cents': last_week},
            'held': held,
            'recent': [{'case_id': r['case_id'], 'payer': r['payer_id'], 'outcome': r['outcome'], 'recovered_cents': r['recovered'],
                        'at': r['created_at'], 'automatic': r['analyst'] == 'auto-approval'} for r in decisions[-5:][::-1]],
            'by_payer': [{'payer': r['payer_id'], 'cents': cents(r['dollars']), 'cases': r['cases']} for r in payers],
            'by_reason': [dict(r) for r in reasons]}


@router.post('/cases/{case_id}/retry')
async def retry_case(case_id: str, session: Session):
    """Re-investigate a blocked or rejected case once per click (bounded at three retries)."""
    from app.requeue import requeue_case
    try:
        result = await requeue_case(session, case_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    await session.commit()
    return result


@router.get('/activity')
async def activity(session: Session, limit: int = Query(12, ge=1, le=50)):
    """Most recently changed cases (row version order), for the live feed."""
    rows = (await session.execute(text("""SELECT c.id, c.status, c.dollars_at_risk, cl.payer_id,
        COALESCE(d.recovered,0) AS recovered FROM ops.case c JOIN core.claim cl ON cl.id=c.claim_id
        LEFT JOIN (SELECT case_id, SUM((payload->>'recovered_cents')::bigint) AS recovered
                   FROM ops.payer_decision GROUP BY case_id) d ON d.case_id=c.id
        ORDER BY c.xmin::text::bigint DESC LIMIT :n"""), {'n': limit})).mappings().all()
    return {'items': [{'case_id': r['id'], 'payer': r['payer_id'], 'risk_cents': cents(r['dollars_at_risk']),
                       'stage': stage_of(r['status'], r['recovered'])[0],
                       'stage_label': stage_of(r['status'], r['recovered'])[1]} for r in rows]}


ROLES = {
    'resolution': ('Case owner', 'Plans the investigation, delegates to specialists, drafts the proposal'),
    'coverage': ('Investigator', 'Eligibility, authorization and medical-necessity policy checks'),
    'audit': ('Investigator', 'Contract-rate recomputation, duplicates and coding edits'),
    'evidence': ('Investigator', 'Finds and cites supporting documents; flags missing records'),
    'validator': ('Verifier', 'Independent recomputation, citation and policy checks; issues the final verdict'),
    'critic': ('Verifier', 'Adversarial review; hands its concerns to the Validator to test'),
    'learning': ('Learning', 'Writes a lesson from every held-back proposal'),
}
_history = {}


@router.get('/agents')
async def agents(session: Session):
    """Live status of the seven agents: reachability, task counts, throughput and recent work."""
    import time
    import httpx
    from common.config import SERVICES
    host = os.getenv('CLAIMFORGE_AGENTS_HOST', '127.0.0.1')
    async with httpx.AsyncClient(timeout=2) as http:
        async def probe(name, service):
            try:
                data = (await http.get(f'http://{host}:{service.port}/status')).json()
                online = True
            except Exception:
                data, online = {'counts': {}, 'recent': []}, False
            counts = data.get('counts', {})
            done = counts.get('completed', 0)
            history = _history.setdefault(name, [])
            history.append((time.time(), done))
            del history[:-60]
            window = [h for h in history if h[0] >= time.time() - 120]
            rate = ((window[-1][1] - window[0][1]) / max(1, window[-1][0] - window[0][0]) * 60) if len(window) > 1 else 0
            role, summary = ROLES[name]
            return {'name': name, 'port': service.port, 'role': role, 'summary': summary, 'online': online,
                    'skills': list(service.skills), 'queued': counts.get('queued', 0), 'running': counts.get('running', 0),
                    'parked': counts.get('parked', 0), 'completed': done, 'failed': counts.get('failed', 0),
                    'per_minute': round(max(0, rate), 1), 'recent': data.get('recent', [])[:6],
                    'in_backend': False, 'reviews': None}
        import asyncio
        items = await asyncio.gather(*(probe(n, s) for n, s in SERVICES.items()))
    return {'agents': items}


@router.get('/routing/{case_id}')
async def routing(case_id: str, session: Session):
    data = await case_detail(case_id, session)
    return {**(data['dispatch'] or {}), 'status': data['status'], 'investigation': data['investigation']}


@router.get('/reviews')
async def reviews(session: Session):
    rows = (await session.execute(text('SELECT case_id,payload,created_at FROM ops.verification ORDER BY created_at DESC LIMIT 100'))).mappings()
    return {'items': [{'case_id': r['case_id'], 'created_at': r['created_at'], 'reviews': r['payload']['reviews']} for r in rows]}


@router.get('/learning')
async def learning(session: Session):
    """Lessons, how often each was recalled by later work, and each agent's current learned rules."""
    from app.api.verification import active_instructions
    lessons = (await session.execute(text("""SELECT l.id,l.agent,l.payer_id,l.cpt,l.check_name,l.lesson,l.instruction,
        l.model,COUNT(s.task_id) AS seen,(ARRAY_AGG(s.case_id ORDER BY s.created_at))[1] AS case_id
        FROM ops.lesson l LEFT JOIN ops.lesson_source s ON s.lesson_id=l.id
        GROUP BY l.id ORDER BY l.created_at DESC LIMIT 100"""))).mappings().all()
    # A task "recalled" a lesson when its id is recorded on the task or on one of its findings.
    recalled = dict((await session.execute(text("""SELECT memory_id, COUNT(DISTINCT case_id) FROM (
        SELECT o.case_id, m AS memory_id FROM ops.routing_outbox o
          CROSS JOIN LATERAL jsonb_array_elements_text(
            COALESCE(o.task_snapshot->'metadata'->'memory_ids','[]'::jsonb)) m
        UNION ALL
        SELECT o.case_id, m FROM ops.routing_outbox o
          CROSS JOIN LATERAL jsonb_array_elements(
            COALESCE(o.task_snapshot#>'{artifacts,0,parts,0,data,findings}','[]'::jsonb)) f
          CROSS JOIN LATERAL jsonb_array_elements_text(COALESCE(f->'memory_ids','[]'::jsonb)) m
        ) used WHERE memory_id LIKE 'LSN-%' GROUP BY memory_id"""))).all())
    agents = []
    for name in ('resolution', 'audit', 'evidence', 'coverage'):
        active = await active_instructions(session, name)
        if active and active['rules']:
            agents.append({'agent': name, 'version': active['version'], 'rules': active['rules']})
    return {'lessons': [{**dict(row), 'recalled': recalled.get(row['id'], 0)} for row in lessons], 'agents': agents}


@router.get('/scoreboard')
async def scoreboard(session: Session):
    from app.demo_evaluation import evaluate_database
    return await evaluate_database(session)


class GenerateClaims(BaseModel):
    count: int = Field(default=100, ge=1, le=500, strict=True)
    seed: int = Field(default=42, ge=0, le=2147483647, strict=True)


@router.post('/generate')
async def generate_claims(body: GenerateClaims, request: Request, session: Session):
    """Bounded local demo ingestion; repeating a seed is safe after a partial failure."""
    if os.getenv('CLAIMFORGE_MODE', 'fixture') != 'fixture':
        raise HTTPException(403, 'Synthetic generation is available only in fixture mode')
    from ingest.pipeline import ingest, screen_event
    from sim.extended import generate_extended

    created = 0
    ids = []
    # One extra, because the fixed test claim (-10423) is left out.
    for event in generate_extended(body.count + 1, body.seed):
        if event['claim_id'].endswith('-10423'):
            continue
        created += int(await ingest(request.app.state.engine, event, event.pop('answer_key', [])))
        # Reuse the worker's PostgreSQL screening/outbox logic synchronously so the
        # browser can show results immediately. Redis replay remains idempotent.
        await screen_event(request.app.state.engine, event)
        ids.append(event['claim_id'])
    flagged = (await session.scalars(select(Case).where(Case.claim_id.in_(ids)).order_by(Case.id))).all()
    return {'seed': body.seed, 'requested': body.count, 'created': created,
            'existing': body.count - created, 'flagged': len(flagged),
            'case_id': flagged[0].id if flagged else None, 'status': 'screened'}


@router.get('/cases/{case_id}/review')
async def get_case_review(case_id: str, session: Session):
    rows = (await session.execute(text("SELECT id,task_id,payload,status,edited_by,analyst,approved_by,note,version FROM ops.proposal_review WHERE case_id=:id ORDER BY created_at"), {"id":case_id})).mappings().all()
    payer = (await session.execute(text("SELECT proposal_id,payload FROM ops.payer_decision WHERE case_id=:id"), {"id":case_id})).mappings().first()
    return {"proposals":[dict(r) for r in rows],"payer_decision":dict(payer) if payer else None}
