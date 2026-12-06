"""Two-stage Redis Streams intake for the final-demo claim/remit pair."""
import argparse
import json
import os
import socket
import time
from datetime import date, datetime, timezone
from hashlib import sha256
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from .store import execute, ingest, initialize, postgres_db, session
from .world import AS_OF, corpus

RAW = "claims.raw"
NORMALIZED = "claims.events"
DEAD = "claims.dead_letter"
Cents = Annotated[int, Field(strict=True, ge=0, le=10000000000)]
Identifier = Annotated[str, Field(min_length=1, max_length=128)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ServiceLine(Model):
    id: Identifier
    cpt: str = Field(pattern=r"^[A-Za-z0-9]{5}$")
    units: int = Field(strict=True, ge=1, le=10000)
    rate: Cents
    evidence: dict[str, Identifier]


class RemitLine(Model):
    id: Identifier
    paid: Cents
    patient: Cents
    carc: str


class Submitted(Model):
    case_id: Identifier
    payer: Identifier
    member: Identifier
    dos: date
    submitted: date
    deadline: date
    lines: list[ServiceLine] = Field(min_length=1)
    # Marks a closed simulation snapshot that intentionally has no remit.
    missing_remit: bool = False


class Remittance(Model):
    lines: list[RemitLine] = Field(min_length=1)


class Event(Model):
    event_id: str = Field(pattern=r"^EVT-.+", max_length=180)
    claim_id: str = Field(pattern=r"^CLM-.+", max_length=128)
    type: Literal["claim.submitted", "remit.received"]
    source: Literal["sim", "demo"]
    ts: AwareDatetime
    sim_ts: AwareDatetime
    history: bool = Field(strict=True)
    payload: Submitted | Remittance

    @model_validator(mode="after")
    def validate_body(self):
        if (self.type == "claim.submitted") != isinstance(self.payload, Submitted):
            raise ValueError("Body does not match event type")
        ids = [line.id for line in self.payload.lines]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate line identifier")
        return self

    def normalized(self):
        result = self.model_dump(mode="json")
        for key in ("ts", "sim_ts"):
            result[key] = getattr(self, key).astimezone(timezone.utc).isoformat()
        for line in result["payload"]["lines"]:
            for field in ("cpt", "carc"):
                if field in line:
                    line[field] = line[field].strip().upper()
        return result


def events(claim):
    now = datetime.now(timezone.utc).isoformat()
    common = dict(claim_id=claim["claim_id"], source="sim", history=claim["history"],
                  ts=now, sim_ts=f"{AS_OF}T12:00:00+00:00")
    header = {k: claim[k] for k in ("case_id","payer","member","dos","submitted","deadline")}
    header["lines"] = [{k: line[k] for k in ("id","cpt","units","rate","evidence")} for line in claim["lines"]]
    payments = [{k: line[k] for k in ("id","paid","patient","carc")} for line in claim["lines"] if line["paid"] is not None]
    header["missing_remit"] = not payments
    for kind, payload in [("claim.submitted", header), ("remit.received", {"lines": payments})]:
        if kind == "claim.submitted" or payments:
            yield dict(common, event_id=f"EVT-{claim['claim_id']}-{kind}", type=kind, payload=payload)


def setup(db):
    initialize(db)
    execute(db, """CREATE TABLE IF NOT EXISTS cf_intake_parts (
        claim_id TEXT PRIMARY KEY, submitted TEXT, remit TEXT)""")
    execute(db, """CREATE TABLE IF NOT EXISTS cf_intake_ids (
        event_id TEXT PRIMARY KEY, digest TEXT NOT NULL)""")


def project(db, event):
    # The caller commits both dedupe and projection before acknowledging Redis.
    body = json.dumps([event["history"], event["payload"]], sort_keys=True, separators=(",", ":"))
    digest = sha256(json.dumps([event["claim_id"], event["type"], body]).encode()).hexdigest()
    inserted = execute(db, "INSERT INTO cf_intake_ids VALUES (?,?) ON CONFLICT DO NOTHING",
                       (event["event_id"], digest)).rowcount
    if not inserted:
        prior = execute(db, "SELECT digest FROM cf_intake_ids WHERE event_id=?", (event["event_id"],)).fetchone()
        if prior["digest"] != digest:
            raise ValueError("Event ID reused with a different body")
        return
    column = "submitted" if event["type"] == "claim.submitted" else "remit"
    # Upsert obtains the claim row lock even if the other half arrived first.
    row = execute(db, f"""INSERT INTO cf_intake_parts(claim_id,{column}) VALUES (?,?)
        ON CONFLICT(claim_id) DO UPDATE SET {column}=COALESCE(cf_intake_parts.{column},excluded.{column})
        RETURNING submitted,remit""", (event["claim_id"], body)).fetchone()
    if row[column] != body:
        raise ValueError("Conflicting immutable fixture part")
    if not row["submitted"]:
        return
    history, claim = json.loads(row["submitted"])
    missing = claim.pop("missing_remit")
    if not row["remit"] and not missing:
        return
    if row["remit"] and missing:
        raise ValueError("Unexpected remit on closed missing-remit snapshot")
    payments = {}
    if row["remit"]:
        remit_history, remit = json.loads(row["remit"])
        history = history or remit_history
        payments = {line["id"]:line for line in remit["lines"]}
        if set(payments) != {line["id"] for line in claim["lines"]}:
            raise ValueError("Claim and remit line IDs do not match")
    for line in claim["lines"]:
        line.update(payments.get(line["id"], {"paid":None, "patient":0, "carc":""}))
    claim.update(claim_id=event["claim_id"], history=history)
    ingest(db, claim)


def make_groups(client):
    from redis.exceptions import ResponseError
    for stream, group in ((RAW,"ingest"), (NORMALIZED,"screening")):
        try:
            client.xgroup_create(stream, group, id="0", mkstream=True)
        except ResponseError as error:
            if not str(error).startswith("BUSYGROUP"):
                raise


def process(client, factory, stream, group, message_id, fields):
    try:
        event = Event.model_validate_json(fields.get("event", "")).normalized()
        if stream == NORMALIZED:
            with session(factory) as db:
                project(db, event)
    except ValueError as error:
        pending = client.xpending_range(stream, group, message_id, message_id, 1)
        if pending and pending[0]["times_delivered"] >= 3:
            with client.pipeline() as pipe:
                pipe.xadd(DEAD, {"stream": stream, "source_id": message_id,
                                 "event":fields.get("event",""), "error":str(error)[:1000]})
                pipe.xack(stream, group, message_id)
                pipe.execute()
        return
    with client.pipeline() as pipe:
        if stream == RAW:
            pipe.xadd(NORMALIZED, {"event":json.dumps(event)})
        pipe.xack(stream, group, message_id)
        pipe.execute()


def consume(client, factory, once=False, idle_ms=30000):
    consumer = f"{socket.gethostname()}-{uuid4().hex}"
    cursors = {RAW:"0-0", NORMALIZED:"0-0"}
    while True:
        worked = False
        for stream, group in ((RAW,"ingest"), (NORMALIZED,"screening")):
            result = client.xautoclaim(stream, group, consumer, idle_ms, cursors[stream], count=100)
            cursors[stream], entries = result[:2]
            batches = client.xreadgroup(group, consumer, {stream:">"}, count=100)
            for mid, fields in entries + (batches[0][1] if batches else []):
                process(client, factory, stream, group, mid, fields)
                worked = True
        if not worked and once:
            return
        if not worked:
            time.sleep(.1)


def main():
    from redis import Redis
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("publish","consume","drain"))
    parser.add_argument("--count",type=int,default=1)
    parser.add_argument("--seed",type=int,default=42)
    args = parser.parse_args()
    client = Redis.from_url(os.getenv("REDIS_URL","redis://localhost:6379"), decode_responses=True)
    make_groups(client)
    if args.mode == "publish":
        for claim, _ in corpus(args.count, args.seed):
            with client.pipeline() as pipe:
                for event in events(claim):
                    pipe.xadd(RAW, {"event":json.dumps(event)})
                pipe.execute()
    else:
        with session(postgres_db) as db:
            setup(db)
        consume(client, postgres_db, once=args.mode == "drain")


if __name__ == "__main__":
    main()
