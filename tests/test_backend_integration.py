"""Unit contracts plus opt-in PostgreSQL checks; run DB checks only on a disposable stack."""

import os
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.claims.world import corpus
from app.core.config import Settings
from app.db.session import build_engine
from app.main import create_app
from app.models.claims import Case, Claim, Document, RoutingOutbox
from app.schemas.claims import ClaimPayload, IntakeEnvelope
from ingest.pipeline import ingest, screen_event
from router.envelope import envelope
from router.main import deliver_one
from screening.rules import evaluate, screen, total_risk
from sim.extended import DECOYS, generate_extended
from sim.generator import generate


def test_extended_rules_match_main_corpus_and_money():
    for index, (event, (_, expected)) in enumerate(zip(generate_extended(120), corpus(120, 42))):
        claim = IntakeEnvelope.model_validate(event).payload
        findings, priority, score = evaluate(claim)
        # Clean-decoy and correct-denial claims are denied lines the corpus did not plant.
        expected = {"R-01"} if index % 60 in DECOYS else expected
        assert {item["rule"] for item in findings} == expected
        assert priority in (0, 1)
        assert score >= 0
    hero = IntakeEnvelope.model_validate(next(generate_extended(1))).payload
    findings = screen(hero)
    assert total_risk(findings) == Decimal("5458.12")
    task = envelope(
        SimpleNamespace(payload=hero.model_dump(mode="json")),
        SimpleNamespace(id="CASE-0042", priority=1),
        findings,
    )
    assert task.subject["lines"][0]["rate"] == "5420"
    assert task.subject["lines"][1]["paid"] == "61.88"
    assert task.subject["lines"][0]["denied"]
    assert {x["kind"] for x in task.subject["screen_reasons"]} == {"R-01", "R-02", "R-03", "R-05", "197"}


def test_default_generator_is_unchanged_and_documents_are_explicit():
    old = list(generate(10))
    assert old[0]["event_id"] == "EVT-42-00000"
    assert old[5]["payload"]["lines"][0]["authorization_ref"].startswith("FIXTURE:")
    assert not ClaimPayload.model_validate(old[5]["payload"]).documents
    extended = IntakeEnvelope.model_validate(next(generate_extended(1))).payload
    ids = {doc.doc_id for doc in extended.documents}
    assert extended.lines[0].authorization_ref in ids
    assert all(doc.text.startswith("SYNTHETIC") for doc in extended.documents)


@pytest.fixture
async def db_engine():
    if os.getenv("CLAIMFORGE_INTEGRATION_TESTS") != "1":
        pytest.skip("Set CLAIMFORGE_INTEGRATION_TESTS=1 only in a migrated disposable PostgreSQL stack")
    engine = build_engine(Settings())
    yield engine
    await engine.dispose()


def unique_event():
    return next(generate_extended(1, int(uuid4().hex[:9], 16)))


async def test_postgres_case_documents_api_and_replay(db_engine):
    event = unique_event()
    assert await ingest(db_engine, event)
    await screen_event(db_engine, event)
    assert not await ingest(db_engine, event)
    await screen_event(db_engine, event)
    payload = IntakeEnvelope.model_validate(event).payload
    async with async_sessionmaker(db_engine)() as session:
        assert (
            await session.scalar(select(func.count()).select_from(Case).where(Case.claim_id == payload.id))
            == 1
        )
        assert (
            await session.scalar(
                select(func.count()).select_from(Document).where(Document.claim_id == payload.id)
            )
            == 3
        )
    app = create_app(Settings())
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            detail = await client.get("/claims/" + payload.id)
            assert detail.status_code == 200
            assert len(detail.json()["screening"]) == 4
            docs = (await client.get("/claims/" + payload.id + "/documents")).json()["documents"]
            auth = next(d for d in docs if d["kind"] == "authorization")
            headers = {"X-Claim-ID": payload.id}
            span = (
                await client.get(
                    "/documents/" + auth["doc_id"] + "/spans", params={"query": auth["text"]}, headers=headers
                )
            ).json()
            assert span["content_hash"] == auth["content_hash"]
            assert (
                await client.get("/documents/" + auth["doc_id"], headers={"X-Claim-ID": "wrong"})
            ).status_code == 403
            result = await client.get(
                "/tools/recompute-line", params={"claim_line_id": payload.lines[1].id}, headers=headers
            )
            assert result.status_code == 200
            assert Decimal(result.json()["amount_usd"]) == Decimal("38.12")
            bad = await client.get(
                "/tools/authorizations",
                params={"member": "wrong", "dos": str(payload.service_date), "cpt": payload.lines[0].cpt},
                headers=headers,
            )
            assert bad.status_code == 403
            cursor = (await client.get("/claims", params={"limit": 1, "flagged": True})).json()["next_cursor"]
            assert (await client.get("/claims", params={"cursor": cursor, "limit": 1})).status_code == 200


async def test_postgres_dispatch_retry_crash_and_stable_id(db_engine):
    event = unique_event()
    await ingest(db_engine, event)
    await screen_event(db_engine, event)
    case_id = event["payload"]["case_id"]
    remote = {}
    seen = []
    now = datetime.now(UTC)

    async def unavailable(env, version):
        raise httpx.ConnectError("offline")

    assert await deliver_one(db_engine, unavailable, case_id, now)
    assert not await deliver_one(db_engine, unavailable, case_id, now)

    class ProcessLost(BaseException):
        pass

    async def send(env, version):
        key = env.case_id + ":" + version
        seen.append(key)
        return remote.setdefault(
            key, {"id": "task-" + case_id, "contextId": case_id, "status": {"state": "TASK_STATE_SUBMITTED"}}
        )

    async def crash(env, version):
        await send(env, version)
        raise ProcessLost()

    with pytest.raises(ProcessLost):
        await deliver_one(db_engine, crash, case_id, now + timedelta(seconds=10))
    assert await deliver_one(db_engine, send, case_id, now + timedelta(seconds=10))
    assert not await deliver_one(db_engine, send, case_id, now + timedelta(seconds=10))
    assert len(remote) == 1 and seen[0] == seen[1]
    async with async_sessionmaker(db_engine)() as session:
        row = await session.scalar(select(RoutingOutbox).where(RoutingOutbox.case_id == case_id))
        assert row.transport == "a2a" and row.attempts == 2
        assert not row.completed
        assert (await session.get(Case, case_id)).status == "investigating"


async def test_legacy_event_replay_after_schema_extension(db_engine):
    from app.models.claims import IntakeEvent
    from ingest.pipeline import digest

    event = next(generate(1, int(uuid4().hex[:9], 16)))
    await ingest(db_engine, event)
    # Simulate a persisted v1 normalized envelope without the new optional fields.
    payload = IntakeEnvelope.model_validate(event).model_dump(mode="json")
    for key in [
        "case_id",
        "service_date",
        "as_of",
        "filing_deadline",
        "eligible",
        "payer_order",
        "documents",
    ]:
        payload["payload"].pop(key)
    old_line_fields = {
        "id",
        "cpt",
        "units",
        "charge",
        "contract_rate",
        "patient_responsibility",
        "paid",
        "carc",
        "authorization_ref",
        "additional_diagnosis_ref",
        "distinct_specimen_ref",
    }
    payload["payload"]["lines"] = [
        {k: v for k, v in line.items() if k in old_line_fields} for line in payload["payload"]["lines"]
    ]
    async with async_sessionmaker(db_engine)() as session, session.begin():
        row = await session.get(IntakeEvent, event["event_id"])
        row.payload = payload
        row.content_hash = digest(
            {"type": payload["type"], "history": payload["history"], "payload": payload["payload"]}
        )
        (await session.get(Claim, event["claim_id"])).payload = payload["payload"]
    assert not await ingest(db_engine, event)
