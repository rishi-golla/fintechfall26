"""PostgreSQL storage for live agent execution, isolated per agent in the a2a schema."""
import asyncio
import json
import re
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from sqlalchemy.engine import make_url

from common.store import LeaseLost, Store

_TABLES = re.compile(r"\b(FROM|INTO|UPDATE|JOIN) (tasks|corrective_attempts|steps|deliveries|events)\b")


class JournalConnection:
    def __init__(self, connection, prefix):
        self.connection = connection
        self.prefix = prefix

    def statement(self, sql):
        return _TABLES.sub(rf"\1 a2a.{self.prefix}_\2", sql).replace("?", "%s")

    def execute(self, sql, args=()):
        return self.connection.execute(self.statement(sql), args)

    def executemany(self, sql, sequences):
        with self.connection.cursor() as cursor:
            cursor.executemany(self.statement(sql), sequences)


class PostgresStore(Store):
    now_sql = "extract(epoch FROM clock_timestamp())"

    def __init__(self, database_url, agent):
        if not re.fullmatch(r"[a-z][a-z_0-9]{0,24}", agent):
            raise ValueError("Invalid journal partition")
        self.prefix = f"journal_{agent}"
        url = make_url(database_url)
        if url.get_backend_name() != "postgresql":
            raise ValueError("The live journal requires PostgreSQL")
        self.dsn = url.set(drivername="postgresql").render_as_string(hide_password=False)

    async def call(self, operation, *args, **kwargs):
        return await asyncio.to_thread(operation, *args, **kwargs)

    def migrate(self):
        ddl = Path(__file__).with_name("migrations").joinpath("001_agent_journal.sql").read_text()
        with self.connect() as db:
            db.execute("SELECT pg_advisory_xact_lock(hashtext(?))", (self.prefix,))
            db.connection.execute(ddl.replace("__PREFIX__", self.prefix))

    @contextmanager
    def connect(self):
        from psycopg import connect
        from psycopg.rows import dict_row

        with connect(self.dsn, row_factory=dict_row, connect_timeout=4,
                     options="-c statement_timeout=5000 -c lock_timeout=4000") as connection:
            yield JournalConnection(connection, self.prefix)

    def clock_args(self):
        return ()

    def ready(self):
        with self.connect() as db:
            return [row["id"] for row in db.execute(
                f"SELECT id FROM tasks WHERE state='queued' OR (state='running' AND lease<={self.now_sql})"
            )]

    def acquire(self, task_id, ttl):
        owner = uuid4().hex
        with self.connect() as db:
            updated = db.execute(f"""
                UPDATE tasks SET state='running',owner=?,lease={self.now_sql}+? WHERE id=?
                AND (state='queued' OR (state='running' AND lease<={self.now_sql}))
            """, (owner, ttl, task_id))
            return owner if updated.rowcount else None

    def renew(self, task_id, owner, ttl):
        with self.connect() as db:
            return bool(db.execute(f"""
                UPDATE tasks SET lease={self.now_sql}+?
                WHERE id=? AND owner=? AND state='running' AND lease>{self.now_sql}
            """, (ttl, task_id, owner)).rowcount)

    def save(self, task_id, owner, name, value):
        with self.connect() as db:
            result = db.execute(f"""
                INSERT INTO steps(task,name,value)
                SELECT id,?,? FROM tasks WHERE id=? AND owner=? AND state='running' AND lease>{self.now_sql}
                FOR UPDATE
            """, (name, json.dumps(value), task_id, owner))
            if not result.rowcount:
                raise LeaseLost(task_id)

    def stage_delivery(self, task_id, key, path, payload, *, owner=None):
        with self.connect() as db:
            result = db.execute(f"""
                INSERT INTO deliveries(id,task_id,path,payload)
                SELECT ?,id,?,? FROM tasks WHERE id=? AND owner=? AND state='running' AND lease>{self.now_sql}
                FOR UPDATE ON CONFLICT DO NOTHING
            """, (key, path, json.dumps(payload), task_id, owner))
            # An existing idempotent projection is expected on retry.
            return bool(result.rowcount)

    def locked_parked(self, db, task_id):
        return db.execute("SELECT followup FROM tasks WHERE id=? AND state='parked' FOR UPDATE",
                          (task_id,)).fetchone()

    def previous_resolution(self, case_id, claim_id, proposal_id):
        with self.connect() as db:
            row = db.execute("""
                SELECT result FROM tasks WHERE state='completed'
                AND payload::jsonb #>> '{env,case_id}'=?
                AND payload::jsonb #>> '{env,claim_id}'=?
                AND result::jsonb #>> '{proposal,proposal_id}'=?
            """, (case_id, claim_id, proposal_id)).fetchone()
        return json.loads(row["result"]) if row else None

    def pending_deliveries(self):
        """Claim one head-of-queue row per task, across competing mesh replicas."""
        owner = uuid4().hex
        with self.connect() as db:
            return list(db.execute(f"""
                WITH eligible AS (
                    SELECT delivery.id FROM deliveries AS delivery
                    WHERE delivery.sent=0 AND delivery.retry_at<={self.now_sql}
                    AND delivery.lease<={self.now_sql}
                    AND NOT EXISTS (
                        SELECT 1 FROM deliveries AS earlier WHERE earlier.task_id=delivery.task_id
                        AND earlier.sequence<delivery.sequence AND earlier.sent=0
                    )
                    ORDER BY delivery.sequence LIMIT 6 FOR UPDATE SKIP LOCKED
                )
                UPDATE deliveries AS delivery SET owner=?,lease={self.now_sql}+120
                FROM eligible WHERE eligible.id=delivery.id RETURNING delivery.*
            """, (owner,)))

    def defer_delivery(self, key, failures, *, owner=None):
        delay = min(300, 2 ** min(failures, 9))
        with self.connect() as db:
            db.execute(f"""
                UPDATE deliveries SET failures=failures+1,retry_at={self.now_sql}+?, owner=NULL, lease=0
                WHERE id=? AND sent=0 AND owner=? AND lease>{self.now_sql}
            """, (delay, key, owner))

    def delivery_sent(self, key, *, owner=None):
        with self.connect() as db:
            db.execute(f"""
                UPDATE deliveries SET sent=1, owner=NULL, lease=0
                WHERE id=? AND owner=? AND lease>{self.now_sql}
            """, (key, owner))
