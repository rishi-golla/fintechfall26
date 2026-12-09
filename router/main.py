"""Dispatch core/ops cases over real A2A HTTP; admission is not investigation completion."""

import argparse
import asyncio
import json
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import or_, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.db.session import build_engine
from app.models.claims import Case, Claim, RoutingOutbox, ScreenResult
from common.wire import get_task
from router.dispatch import dispatch as a2a_dispatch
from router.envelope import envelope

TERMINAL = {"TASK_STATE_COMPLETED", "TASK_STATE_FAILED", "TASK_STATE_REJECTED", "TASK_STATE_CANCELED"}


def record_task(row, case, task):
    if not task.get("id") or task.get("contextId") != case.id:
        raise ValueError("Agent returned an invalid task identity or context")
    state = task.get("status", {}).get("state")
    if state not in TERMINAL | {"TASK_STATE_SUBMITTED", "TASK_STATE_WORKING", "TASK_STATE_INPUT_REQUIRED"}:
        raise ValueError("Agent returned an unknown task state")
    if row.task_state != state:
        print(json.dumps({"event":"agent_state_changed","case_id":case.id,"task_id":task["id"],"state":state}), flush=True)
    row.task_id, row.task_state, row.task_snapshot = task["id"], state, task
    row.delivered, row.transport, row.completed = True, "a2a", state in TERMINAL
    row.last_error, row.retry_at = None, None
    if state == "TASK_STATE_COMPLETED":
        case.status = "proposed"
    elif state == "TASK_STATE_INPUT_REQUIRED":
        case.status = "awaiting_documentation"
    elif state in TERMINAL:
        case.status = "failed"
    else:
        case.status = "investigating"


async def deliver_one(engine, send, case_id=None, now=None):
    now = now or datetime.now(UTC)
    async with async_sessionmaker(engine)() as session, session.begin():
        query = (
            select(RoutingOutbox, Case, Claim, ScreenResult)
            .join(Case, Case.id == RoutingOutbox.case_id)
            .join(Claim, Claim.id == Case.claim_id)
            .join(ScreenResult, ScreenResult.claim_id == Claim.id)
            .where(
                RoutingOutbox.delivered.is_(False),
                or_(RoutingOutbox.retry_at.is_(None), RoutingOutbox.retry_at <= now),
            )
            .order_by(Case.priority, Case.score.desc(), Case.id)
            .limit(1)
            .with_for_update(of=RoutingOutbox, skip_locked=True)
        )
        if case_id:
            query = query.where(Case.id == case_id)
        result = (await session.execute(query)).first()
        if result is None:
            return False
        row, case, claim, screening = result
        row.attempts += 1
        try:
            task = await send(envelope(claim, case, screening.findings), row.id.rsplit(":", 1)[1])
            record_task(row, case, task)
        except (httpx.HTTPError, ValueError, KeyError, TimeoutError) as exc:
            row.retry_at = now + timedelta(seconds=min(300, 2 ** min(row.attempts, 8)))
            row.last_error = type(exc).__name__
        # Cancellation/crash rolls back; remote receiver dedupes the stable case/version key.
        return True


async def reconcile(engine, http, case_id=None, limit=20):
    async with async_sessionmaker(engine)() as session, session.begin():
        query = (
            select(RoutingOutbox)
            .where(
                RoutingOutbox.delivered.is_(True),
                RoutingOutbox.completed.is_(False),
                RoutingOutbox.transport == "a2a",
            )
            .order_by(RoutingOutbox.polled_at.asc().nullsfirst(), RoutingOutbox.id)
        )
        if case_id:
            query = query.where(RoutingOutbox.case_id == case_id)
        rows = list((await session.scalars(query.limit(limit).with_for_update(skip_locked=True))).all())
        for row in rows:
            row.polled_at = datetime.now(UTC)
            case = await session.get(Case, row.case_id)
            try:
                task = await get_task(http, "resolution", row.task_id)
                if task.get("id") != row.task_id:
                    raise ValueError("Task ID changed")
                record_task(row, case, task)
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                row.last_error = type(exc).__name__


async def dispatch(engine, case_id=None, limit=20):
    count = 0
    async with httpx.AsyncClient(timeout=10) as http:

        async def send(env, version):
            return await a2a_dispatch(http, env, version)

        while count < limit and await deliver_one(engine, send, case_id):
            count += 1
        # Check on more tasks than were just sent: never-polled tasks go first, so an equal number
        # would starve older, finished ones when claims arrive quickly.
        await reconcile(engine, http, case_id, limit * 5)
    from fastapi import HTTPException

    from app.api.verification import verify_case

    async with async_sessionmaker(engine)() as session:
        pending = (await session.execute(text("""SELECT r.case_id FROM ops.routing_outbox r
            LEFT JOIN ops.verification v ON v.task_id=r.task_id
            JOIN ops.case c ON c.id=r.case_id
            WHERE r.task_state='TASK_STATE_COMPLETED' AND v.task_id IS NULL AND c.status NOT IN ('verification_blocked','awaiting_documentation','awaiting_remittance','no_action_needed','needs_manual_review','denial_accepted')
            AND (CAST(:case_id AS text) IS NULL OR r.case_id=:case_id) ORDER BY r.id LIMIT :limit"""),
            {"case_id": case_id, "limit": limit})).scalars().all()

    # Each verification waits on a model review, so several run at once to keep cases moving.
    slots = asyncio.Semaphore(6)

    async def finish(pending_id):
        async with slots, async_sessionmaker(engine)() as session:
            try:
                await verify_case(session, pending_id)
                await session.commit()
                print(json.dumps({"event":"verification_finished","case_id":pending_id}), flush=True)
            except HTTPException as exc:
                await session.rollback()
                if exc.status_code == 503:
                    # Verification agents are restarting or busy: leave the case as is and retry next cycle.
                    print(json.dumps({"event": "verification_deferred", "case_id": pending_id,
                                      "reason": str(exc.detail)}), flush=True)
                    return
                # Do not let a completed but invalid artifact starve other reviews.
                await session.execute(text("UPDATE ops.case SET status='verification_blocked' WHERE id=:id"),
                                      {"id": pending_id})
                await session.execute(text("UPDATE ops.routing_outbox SET last_error=:error WHERE case_id=:id"),
                                      {"id": pending_id, "error": str(exc.detail)})
                await session.commit()

    await asyncio.gather(*(finish(pending_id) for pending_id in pending))
    return count


async def main(once=False, case_id=None, limit=20):
    engine = build_engine(Settings())
    try:
        while True:
            print(json.dumps({"attempted": await dispatch(engine, case_id, limit), "transport": "a2a"}))
            if once:
                break
            await asyncio.sleep(1)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--case-id")
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    asyncio.run(main(args.once, args.case_id, args.limit))
