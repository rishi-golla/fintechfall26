"""Task journal with atomic admission, fenced leases and resumable checkpoints."""
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5


class LeaseLost(RuntimeError):
    pass


class Store:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY, key TEXT UNIQUE NOT NULL, payload TEXT NOT NULL,
                    state TEXT NOT NULL DEFAULT 'queued', owner TEXT,
                    lease REAL NOT NULL DEFAULT 0, result TEXT, waiting TEXT, followup TEXT
                );
                CREATE TABLE IF NOT EXISTS corrective_attempts (
                    case_id TEXT NOT NULL, attempt INTEGER NOT NULL, task_id TEXT NOT NULL,
                    PRIMARY KEY(case_id, attempt)
                );
                INSERT OR IGNORE INTO corrective_attempts(case_id, attempt, task_id)
                SELECT json_extract(payload, '$.env.case_id'),
                       CAST(json_extract(payload, '$.env.subject.attempt') AS INTEGER), id
                FROM tasks WHERE json_extract(payload, '$.env.task_type') = 'reinvestigate_case'
                AND json_extract(payload, '$.env.subject.attempt') IN (2, 3);
                CREATE TABLE IF NOT EXISTS steps (
                    task TEXT NOT NULL, name TEXT NOT NULL, value TEXT NOT NULL,
                    PRIMARY KEY(task, name)
                );
                CREATE TABLE IF NOT EXISTS deliveries (
                    id TEXT PRIMARY KEY, task_id TEXT NOT NULL, path TEXT NOT NULL,
                    payload TEXT NOT NULL, sent INTEGER NOT NULL DEFAULT 0,
                    failures INTEGER NOT NULL DEFAULT 0, retry_at REAL NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL, sent INTEGER NOT NULL DEFAULT 0
                );
            """)
            delivery_columns = {row["name"] for row in db.execute("PRAGMA table_info(deliveries)")}
            if "failures" not in delivery_columns:
                db.execute("ALTER TABLE deliveries ADD COLUMN failures INTEGER NOT NULL DEFAULT 0")
            if "retry_at" not in delivery_columns:
                db.execute("ALTER TABLE deliveries ADD COLUMN retry_at REAL NOT NULL DEFAULT 0")
            if "sent" not in {row["name"] for row in db.execute("PRAGMA table_info(events)")}:
                db.execute("ALTER TABLE events ADD COLUMN sent INTEGER NOT NULL DEFAULT 0")

    async def call(self, operation, *args, **kwargs):
        return operation(*args, **kwargs)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def admit(self, agent, key, payload):
        task_id = str(uuid5(NAMESPACE_URL, f"claimforge:{agent}:{key}"))
        data = json.dumps(payload, sort_keys=True)
        with self.connect() as db:
            env = payload["env"]
            attempt = env.get("subject", {}).get("attempt")
            if agent == "resolution" and env["task_type"] == "reinvestigate_case" and attempt in (2, 3):
                db.execute("INSERT INTO corrective_attempts VALUES (?,?,?) ON CONFLICT DO NOTHING",
                           (env["case_id"], attempt, task_id))
                recorded = db.execute("SELECT task_id FROM corrective_attempts WHERE case_id=? AND attempt=?",
                                      (env["case_id"], attempt)).fetchone()
                if recorded["task_id"] != task_id:
                    raise ValueError("Corrective attempt already admitted for this case")
            db.execute("INSERT INTO tasks(id,key,payload) VALUES(?,?,?) ON CONFLICT DO NOTHING",
                       (task_id, key, data))
            existing = db.execute("SELECT payload FROM tasks WHERE id=?", (task_id,)).fetchone()
            if existing["payload"] != data:
                raise ValueError("Idempotency key already belongs to different task input")
        return task_id

    def get(self, task_id):
        with self.connect() as db:
            return db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()

    def ready(self):
        with self.connect() as db:
            return [row["id"] for row in db.execute(
                "SELECT id FROM tasks WHERE state='queued' OR (state='running' AND lease<=?)",
                (time.time(),))]

    def status(self, limit=8):
        """Aggregate task counts and the most recently active tasks (no document or patient text)."""
        with self.connect() as db:
            counts = {row["state"]: row["n"] for row in db.execute(
                "SELECT state, COUNT(*) AS n FROM tasks GROUP BY state")}
            rows = db.execute("SELECT id,state,payload FROM tasks ORDER BY lease DESC LIMIT ?", (limit,)).fetchall()
        recent = []
        for row in rows:
            env = json.loads(row["payload"]).get("env", {})
            recent.append({"task_id": row["id"], "state": row["state"], "case_id": env.get("case_id"),
                           "skill": env.get("task_type")})
        return {"counts": counts, "recent": recent}

    def acquire(self, task_id, ttl):
        owner = uuid4().hex
        now = time.time()
        with self.connect() as db:
            updated = db.execute("""
                UPDATE tasks SET state='running',owner=?,lease=? WHERE id=?
                AND (state='queued' OR (state='running' AND lease<=?))
            """, (owner, now + ttl, task_id, now))
            return owner if updated.rowcount else None

    def renew(self, task_id, owner, ttl):
        with self.connect() as db:
            return bool(db.execute("""
                UPDATE tasks SET lease=? WHERE id=? AND owner=? AND state='running' AND lease>?
            """, (time.time() + ttl, task_id, owner, time.time())).rowcount)

    def checkpoint(self, task_id, name):
        with self.connect() as db:
            return db.execute("SELECT value FROM steps WHERE task=? AND name=?",
                              (task_id, name)).fetchone()

    def save(self, task_id, owner, name, value):
        with self.connect() as db:
            written = db.execute("""
                INSERT INTO steps(task,name,value)
                SELECT id,?,? FROM tasks WHERE id=? AND owner=? AND state='running' AND lease>?
            """, (name, json.dumps(value), task_id, owner, time.time()))
            if not written.rowcount:
                raise LeaseLost(task_id)

    now_sql = "?"

    def finish(self, task_id, owner, state, value, deliveries=()):
        with self.connect() as db:
            return self.finish_transaction(db, task_id, owner, state, value, deliveries)

    def finish_transaction(self, db, task_id, owner, state, value, deliveries):
        field = "waiting" if state == "parked" else "result"
        updated = db.execute(f"""
            UPDATE tasks SET state=?, {field}=?, owner=NULL, lease=0
            WHERE id=? AND owner=? AND state='running' AND lease>{self.now_sql}
        """, (state, json.dumps(value), task_id, owner, *self.clock_args()))
        if not updated.rowcount:
            return False
        db.executemany("INSERT INTO deliveries(id,task_id,path,payload) VALUES(?,?,?,?) ON CONFLICT DO NOTHING",
                       ((key, task_id, path, json.dumps(payload)) for key, path, payload in deliveries))
        return True

    def clock_args(self):
        return (time.time(),)

    def stage_delivery(self, task_id, key, path, payload, *, owner=None):
        with self.connect() as db:
            db.execute("INSERT INTO deliveries(id,task_id,path,payload) VALUES(?,?,?,?) ON CONFLICT DO NOTHING",
                       (key, task_id, path, json.dumps(payload)))

    def pending_deliveries(self):
        with self.connect() as db:
            return list(db.execute("""
                SELECT * FROM deliveries AS delivery WHERE delivery.sent=0 AND delivery.retry_at<=?
                AND NOT EXISTS (
                    SELECT 1 FROM deliveries AS earlier WHERE earlier.task_id=delivery.task_id
                    AND earlier.rowid<delivery.rowid AND earlier.sent=0 AND earlier.retry_at>?
                )
                ORDER BY delivery.rowid LIMIT 100
            """, (time.time(), time.time())))

    def defer_delivery(self, key, failures, *, owner=None):
        delay = min(300, 2 ** min(failures, 9))
        with self.connect() as db:
            db.execute("UPDATE deliveries SET failures=failures+1,retry_at=? WHERE id=? AND sent=0",
                       (time.time() + delay, key))

    def delivery_sent(self, key, *, owner=None):
        with self.connect() as db:
            db.execute("UPDATE deliveries SET sent=1 WHERE id=?", (key,))

    def previous_resolution(self, case_id, claim_id, proposal_id):
        with self.connect() as db:
            row = db.execute("""
                SELECT result FROM tasks WHERE state='completed'
                AND json_extract(payload, '$.env.case_id')=?
                AND json_extract(payload, '$.env.claim_id')=?
                AND json_extract(result, '$.proposal.proposal_id')=?
            """, (case_id, claim_id, proposal_id)).fetchone()
        return json.loads(row["result"]) if row else None

    def locked_parked(self, db, task_id):
        db.execute("BEGIN IMMEDIATE")
        return db.execute("SELECT followup FROM tasks WHERE id=? AND state='parked'", (task_id,)).fetchone()

    def resume(self, task_id, payload):
        with self.connect() as db:
            row = self.locked_parked(db, task_id)
            if row is None:
                return False
            if "documentation_received" in payload:
                previous = json.loads(row["followup"] or "{}").get("documentation_received", [])
                payload = {**payload, "documentation_received": sorted(set(previous) |
                                                                       set(payload["documentation_received"]))}
            db.execute("UPDATE tasks SET state='queued',followup=? WHERE id=?",
                       (json.dumps(payload), task_id))
            return True

    def parked(self):
        with self.connect() as db:
            return list(db.execute("SELECT * FROM tasks WHERE state='parked'"))

    def event(self, event_id, kind, payload):
        with self.connect() as db:
            db.execute("INSERT INTO events(id,kind,payload) VALUES(?,?,?) ON CONFLICT DO NOTHING",
                       (event_id, kind, json.dumps(payload)))

    def pending_events(self):
        with self.connect() as db:
            return list(db.execute("SELECT * FROM events WHERE sent=0 LIMIT 100"))

    def sent(self, event_id):
        with self.connect() as db:
            db.execute("UPDATE events SET sent=1 WHERE id=?", (event_id,))
