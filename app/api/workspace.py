"""Dashboard projections over the shared PostgreSQL claims and review tables."""
import os
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text

from app.api.claims import Session, case as case_detail
from app.models.claims import Case, Claim, RoutingOutbox, ScreenResult

router = APIRouter(prefix='/workspace')


def cents(value):
    return int(Decimal(str(value)) * 100)


def projection(case, claim, screening):
    findings = (screening.findings if screening else [])
    return {'case_id': case.id, 'claim_id': claim.id, 'payer': claim.payer_id,
            'priority': f'P{case.priority}', 'status': case.status, 'risk_cents': cents(case.dollars_at_risk),
            'deadline': claim.payload.get('filing_deadline'), 'reasons': sorted({r['rule'] for r in findings})}


@router.get('/cases')
async def cases(session: Session, payer: str = '', priority: str = '', cursor: str = '',
                page: int | None = Query(None, ge=1),
                sort: str = Query('priority', pattern='^(priority|risk)$'), limit: int = Query(25, ge=1, le=200),
                cpt: str = '', carc: str = '', reason: str = '', routing: str = '',
                min_cents: int | None = None, max_cents: int | None = None, due_by: date | None = None):
    query = select(Case, Claim, ScreenResult, RoutingOutbox).join(Claim, Claim.id == Case.claim_id).join(
        ScreenResult, ScreenResult.claim_id == Claim.id).outerjoin(RoutingOutbox, RoutingOutbox.case_id == Case.id)
    if payer:
        query = query.where(Claim.payer_id == payer)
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
    if page is not None and cursor:
        raise HTTPException(422, 'Use either page or cursor, not both')
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    total_pages = (total + limit - 1) // limit
    current_page = min(page or 1, max(1, total_pages))
    from sqlalchemy import tuple_
    ordering = (Case.priority, -Case.score, Case.id) if sort == 'priority' else (-Case.dollars_at_risk, Case.id)
    if cursor:
        previous = await session.get(Case, cursor)
        if not previous:
            raise HTTPException(422, 'Invalid cursor')
        values = (previous.priority, -previous.score, previous.id) if sort == 'priority' else (-previous.dollars_at_risk, previous.id)
        query = query.where(tuple_(*ordering) > values)
    if page is not None:
        query = query.offset((current_page - 1) * limit)
    rows = (await session.execute(query.order_by(*ordering).limit(limit + 1))).all()
    items = [projection(c, cl, s) for c, cl, s, _ in rows[:limit]]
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
    return {'payer': claim.payer_id, 'deadline': data.get('filing_deadline'),
            'dos': data.get('service_date') or data['submitted_at'][:10],
            'lines': [{**line, 'rate': cents(line['contract_rate']),
                       'patient': cents(line['patient_responsibility']),
                       'paid': None if line['paid'] is None else cents(line['paid'])} for line in data['lines']]}


@router.get('/overview')
async def overview(session: Session):
    total_risk = await session.scalar(select(func.coalesce(func.sum(Case.dollars_at_risk), 0)))
    return {'claims': await session.scalar(select(func.count()).select_from(Claim)),
            'cases': await session.scalar(select(func.count()).select_from(Case)),
            'risk_cents': cents(total_risk),
            'urgent': await session.scalar(select(func.count()).select_from(Case).where(Case.priority == 0)),
            'recovered_cents': 0}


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
    versions = (await session.execute(text('SELECT agent,version,run_id FROM ops.instruction_version ORDER BY agent,version DESC'))).mappings().all()
    benchmarks = (await session.execute(text('SELECT run_id,payload FROM ops.learning_benchmark ORDER BY run_id LIMIT 100'))).mappings().all()
    return {'instructions': [dict(r) for r in versions], 'benchmarks': [dict(r) for r in benchmarks]}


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
    for event in generate_extended(body.count, body.seed):
        created += int(await ingest(request.app.state.engine, event))
        # Reuse the worker's PostgreSQL screening/outbox logic synchronously so the
        # browser can show results immediately. Redis replay remains idempotent.
        await screen_event(request.app.state.engine, event)
        ids.append(event['claim_id'])
    flagged = (await session.scalars(select(Case).where(Case.claim_id.in_(ids)).order_by(Case.id))).all()
    return {'seed': body.seed, 'requested': body.count, 'created': created,
            'existing': body.count - created, 'flagged': len(flagged),
            'case_id': flagged[0].id if flagged else None, 'status': 'screened'}
