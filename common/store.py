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
                CREATE TABLE IF NOT EXISTS steps (
                    task TEXT NOT NULL, name TEXT NOT NULL, value TEXT NOT NULL,
                    PRIMARY KEY(task, name)
                );
                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL, sent INTEGER NOT NULL DEFAULT 0
                );
            """)
            if "sent" not in {row["name"] for row in db.execute("PRAGMA table_info(events)")}:
                db.execute("ALTER TABLE events ADD COLUMN sent INTEGER NOT NULL DEFAULT 0")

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
            db.execute("INSERT OR IGNORE INTO tasks(id,key,payload) VALUES(?,?,?)",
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

    def finish(self, task_id, owner, state, value):
        field = "waiting" if state == "parked" else "result"
        with self.connect() as db:
            db.execute(f"""
                UPDATE tasks SET state=?, {field}=?, owner=NULL, lease=0
                WHERE id=? AND owner=? AND state='running' AND lease>?
            """, (state, json.dumps(value), task_id, owner, time.time()))

    def resume(self, task_id, payload):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT followup FROM tasks WHERE id=? AND state='parked'",
                             (task_id,)).fetchone()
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
            db.execute("INSERT OR IGNORE INTO events(id,kind,payload) VALUES(?,?,?)",
                       (event_id, kind, json.dumps(payload)))

    def pending_events(self):
        with self.connect() as db:
            return list(db.execute("SELECT * FROM events WHERE sent=0 LIMIT 100"))

    def sent(self, event_id):
        with self.connect() as db:
            db.execute("UPDATE events SET sent=1 WHERE id=?", (event_id,))
