"""Durable load-test projection for immutable synthetic claim snapshots."""
import hashlib
import json
import sqlite3
from contextlib import contextmanager

from .documents import documents
from .screen import screen
from .world import AS_OF


def sqlite_db(path):
    db = sqlite3.connect(path, timeout=20)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def execute(db, sql, args=()):
    if not isinstance(db, sqlite3.Connection):
        sql = sql.replace("?", "%s")
    return db.execute(sql, args)


def postgres_db(settings=None):
    import psycopg
    from psycopg.rows import dict_row

    from app.core.config import Settings
    settings = settings or Settings()
    return psycopg.connect(dbname=settings.postgres_db, user=settings.postgres_user,
                           password=settings.postgres_password.get_secret_value(),
                           host=settings.postgres_host, port=settings.postgres_port,
                           row_factory=dict_row, connect_timeout=5)


@contextmanager
def session(factory):
    db = factory()
    try:
        with db:
            yield db
    finally:
        db.close()


def initialize(db):
    from .review import setup_review
    for statement in (
        """CREATE TABLE IF NOT EXISTS cf_claim (
        claim_id TEXT PRIMARY KEY, payer TEXT NOT NULL, digest TEXT NOT NULL,
        payload TEXT NOT NULL, flagged INTEGER NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS cf_case (
        case_id TEXT PRIMARY KEY, claim_id TEXT UNIQUE NOT NULL REFERENCES cf_claim,
        priority TEXT NOT NULL, score INTEGER NOT NULL, risk_cents BIGINT NOT NULL,
        reasons TEXT NOT NULL, version TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS cf_route (
        case_id TEXT PRIMARY KEY REFERENCES cf_case, task_id TEXT, attempts INTEGER NOT NULL DEFAULT 0,
        retry_at BIGINT NOT NULL DEFAULT 0)""",
        """CREATE TABLE IF NOT EXISTS cf_document (
        doc_id TEXT PRIMARY KEY, claim_id TEXT NOT NULL REFERENCES cf_claim, payload TEXT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS cf_document_claim ON cf_document(claim_id)",
        "CREATE INDEX IF NOT EXISTS cf_queue ON cf_case(priority, score DESC, case_id)",
        "CREATE INDEX IF NOT EXISTS cf_risk ON cf_case(risk_cents DESC, case_id)",
        "CREATE INDEX IF NOT EXISTS cf_payer ON cf_claim(payer, claim_id)",
        "CREATE INDEX IF NOT EXISTS cf_flagged ON cf_claim(flagged, claim_id)",
    ):
        execute(db, statement)
    setup_review(db)


def ingest(db, claim):
    payload = json.dumps(claim, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(payload.encode()).hexdigest()
    result = screen(claim, AS_OF)
    opened = bool(result["reasons"]) and not claim["history"]
    inserted = execute(db, """INSERT INTO cf_claim VALUES (?,?,?,?,?)
        ON CONFLICT(claim_id) DO NOTHING""", (claim["claim_id"], claim["payer"], digest,
                                               payload, int(opened))).rowcount
    if not inserted:
        old = execute(db, "SELECT digest FROM cf_claim WHERE claim_id=?", (claim["claim_id"],)).fetchone()
        if old["digest"] != digest:
            raise ValueError(f"Conflicting load fixture for {claim['claim_id']}")
    else:
        for doc in documents(claim):
            execute(db, "INSERT INTO cf_document VALUES (?,?,?)",
                    (doc["doc_id"], claim["claim_id"], json.dumps(doc)))
    if inserted and opened:
        execute(db, "INSERT INTO cf_case VALUES (?,?,?,?,?,?,?)",
                (claim["case_id"], claim["claim_id"], result["priority"], result["score"],
                 result["risk_cents"], json.dumps(result["reasons"]), result["version"]))
        execute(db, "INSERT INTO cf_route(case_id) VALUES (?)", (claim["case_id"],))
    return result
