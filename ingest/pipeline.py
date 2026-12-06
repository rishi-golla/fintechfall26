"""Durable intake -> normalized outbox -> screening, with replay-safe database writes."""

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.claims import (
    Case,
    Claim,
    ClaimLine,
    Document,
    IntakeEvent,
    RoutingOutbox,
    ScreenResult,
)
from app.schemas.claims import ClaimPayload, IntakeEnvelope
from screening.rules import VERSION, evaluate, total_risk


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


async def ingest(engine, raw, answer_key=None):
    event = IntakeEnvelope.model_validate(raw)
    data = event.model_dump(mode="json")
    # Transport IDs/timestamps don't change the content identity.
    content_hash = digest({"type": event.type, "history": event.history, "payload": data["payload"]})
    async with async_sessionmaker(engine)() as session, session.begin():
        existing = await session.get(IntakeEvent, event.event_id)
        if existing:
            previous = IntakeEnvelope.model_validate(existing.payload).model_dump(mode="json")
            if (
                digest(
                    {"type": previous["type"], "history": previous["history"], "payload": previous["payload"]}
                )
                != content_hash
            ):
                raise ValueError("Event ID reused with different content")
            return False
        accepted = await session.scalar(
            insert(IntakeEvent)
            .values(
                id=event.event_id,
                content_hash=content_hash,
                payload=data,
                published=False,
            )
            .on_conflict_do_nothing()
            .returning(IntakeEvent.id)
        )
        if not accepted:
            return False
        payload = event.payload
        claim = await session.get(Claim, payload.id)
        if claim and ClaimPayload.model_validate(claim.payload).model_dump(mode="json") != data["payload"]:
            raise ValueError("Claim ID already exists with different content; update events not implemented")
        if not claim:
            await session.execute(
                insert(Claim)
                .values(
                    id=payload.id,
                    payer_id=payload.payer_id,
                    patient_id=payload.patient_id,
                    submitted_at=payload.submitted_at,
                    status=(
                        "pending"
                        if any(x.paid is None for x in payload.lines)
                        else "denied"
                        if any(x.paid == 0 and x.carc for x in payload.lines)
                        else "paid"
                    ),
                    payload=data["payload"],
                )
                .on_conflict_do_nothing()
            )
            for line in payload.lines:
                await session.execute(
                    insert(ClaimLine).values(
                        id=line.id,
                        claim_id=payload.id,
                        cpt=line.cpt,
                        charge=line.charge,
                        paid=line.paid,
                        carc=line.carc,
                    )
                )
        for doc in payload.documents:
            await session.execute(
                insert(Document)
                .values(
                    id=doc.doc_id,
                    claim_id=payload.id,
                    kind=doc.kind,
                    text=doc.text,
                    content_hash=hashlib.sha256(doc.text.encode()).hexdigest(),
                    page_map=[{"page": 1, "start": 0, "end": len(doc.text)}],
                )
                .on_conflict_do_nothing()
            )
        # Labels live in a separately permissioned schema and are excluded from
        # the IntakeEnvelope sent to agents.
        for label in (answer_key or []):
            await session.execute(text("""INSERT INTO answer_key.planted_issue
                (claim_id,scenario,claim_line_id,scenario_code,expected_kind,expected_action,expected_recovery)
                VALUES (:claim_id,:scenario,:line,:code,:kind,:action,:recovery)
                ON CONFLICT (claim_id,scenario) DO NOTHING"""),
                {"claim_id": payload.id, "scenario": label["scenario"], "line": label["claim_line_id"],
                 "code": label["scenario_code"], "kind": label["expected_kind"],
                 "action": label["expected_action"], "recovery": label["expected_recovery"]})
    print(json.dumps({"event":"claim_ingested","claim_id":payload.id}), flush=True)
    return True


async def publish_pending(engine, redis):
    count = 0
    while True:
        async with async_sessionmaker(engine)() as session, session.begin():
            rows = list(
                (
                    await session.scalars(
                        select(IntakeEvent)
                        .where(IntakeEvent.published.is_(False))
                        .order_by(IntakeEvent.id)
                        .limit(200)
                        .with_for_update(skip_locked=True)
                    )
                ).all()
            )
            if not rows:
                return count
            pipe = redis.pipeline(transaction=False)
            for row in rows:
                pipe.xadd("claims.events", {"event": json.dumps(row.payload)})
            await pipe.execute()
            for row in rows:
                row.published = True
            count += len(rows)
    # If a crash occurs after XADD but before commit, replay is safe at screening.


async def screen_event(engine, raw):
    event = IntakeEnvelope.model_validate(raw)
    if event.history:
        return
    findings, priority, score = evaluate(event.payload)
    async with async_sessionmaker(engine)() as session, session.begin():
        inserted = await session.scalar(
            insert(ScreenResult)
            .values(claim_id=event.claim_id, version=VERSION, findings=findings)
            .on_conflict_do_nothing()
            .returning(ScreenResult.claim_id)
        )
        if not inserted or not findings:
            return
        case_id = event.payload.case_id or "CASE-" + event.claim_id.removeprefix("CLM-")
        session.add(
            Case(
                id=case_id,
                claim_id=event.claim_id,
                status="queued",
                priority=priority,
                score=score,
                dollars_at_risk=total_risk(findings),
            )
        )
        await session.flush()
        session.add(RoutingOutbox(id=f"{case_id}:{VERSION}", case_id=case_id, delivered=False))
