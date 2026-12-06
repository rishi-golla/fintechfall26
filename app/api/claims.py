from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.models.claims import Case, Claim, ClaimLine, RoutingOutbox, ScreenResult

router = APIRouter()
Session = Annotated[AsyncSession, Depends(get_session)]


@router.get("/claims")
async def claims(
    session: Session,
    after: str = "",
    limit: int = Query(50, ge=1, le=200),
    payer: str | None = None,
    status: str | None = None,
    cursor: str | None = None,
    flagged: bool | None = None,
):
    if cursor is not None:
        if after and cursor != after:
            raise HTTPException(400, "after and cursor disagree")
        after = cursor
    query = select(Claim).where(Claim.id > after).order_by(Claim.id).limit(limit + 1)
    if flagged is not None:
        has_case = select(Case.id).where(Case.claim_id == Claim.id).exists()
        query = query.where(has_case if flagged else ~has_case)
    if payer:
        query = query.where(Claim.payer_id == payer)
    if status:
        query = query.where(Claim.status == status)
    rows = list((await session.scalars(query)).all())
    return {
        "items": [
            {**r.payload, "claim_id": r.id, "payer": r.payer_id, "status": r.status} for r in rows[:limit]
        ],
        "next_cursor": rows[limit - 1].id if len(rows) > limit else None,
    }


@router.get("/claims/{claim_id}")
async def claim(claim_id: str, session: Session):
    row = await session.get(Claim, claim_id)
    if not row:
        raise HTTPException(404, "Claim not found")
    result = await session.get(ScreenResult, claim_id)
    return {**row.payload, "screening": result.findings if result else []}


@router.get("/cases")
async def cases(session: Session, after: str = "", limit: int = Query(50, ge=1, le=200)):
    rows = list(
        (await session.scalars(select(Case).where(Case.id > after).order_by(Case.id).limit(limit + 1))).all()
    )
    return {
        "items": [
            {
                "id": r.id,
                "case_id": r.id,
                "priority": f"P{r.priority}",
                "score": r.score,
                "claim_id": r.claim_id,
                "status": r.status,
                "dollars_at_risk": str(r.dollars_at_risk),
            }
            for r in rows[:limit]
        ],
        "next_cursor": rows[limit - 1].id if len(rows) > limit else None,
    }


@router.get("/cases/{case_id}")
async def case(case_id: str, session: Session):
    row = await session.get(Case, case_id)
    if not row:
        raise HTTPException(404, "Case not found")
    result = await session.get(ScreenResult, row.claim_id)
    route = await session.scalar(select(RoutingOutbox).where(RoutingOutbox.case_id == row.id))
    return {
        "id": row.id,
        "case_id": row.id,
        "priority": f"P{row.priority}",
        "score": row.score,
        "dispatch": None
        if not route
        else {
            "transport": route.transport,
            "task_id": route.task_id,
            "state": route.task_state,
            "attempts": route.attempts,
            "last_error": route.last_error,
        },
        "investigation": route.task_snapshot if route else None,
        "claim_id": row.claim_id,
        "status": row.status,
        "dollars_at_risk": str(row.dollars_at_risk),
        "findings": result.findings,
    }


@router.get("/metrics/overview")
async def metrics(session: Session):
    result = {}
    for name, model in [
        ("claims", Claim),
        ("lines", ClaimLine),
        ("cases", Case),
        ("screened", ScreenResult),
        ("routing_entries", RoutingOutbox),
    ]:
        result[name] = await session.scalar(select(func.count()).select_from(model))
    result["a2a_dispatched"] = await session.scalar(
        select(func.count())
        .select_from(RoutingOutbox)
        .where(RoutingOutbox.delivered.is_(True), RoutingOutbox.transport == "a2a")
    )
    return result
