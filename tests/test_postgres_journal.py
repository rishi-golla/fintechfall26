"""Run against a disposable database with CLAIMFORGE_TEST_POSTGRES_URL."""
import asyncio
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from common.fixtures import hero
from common.postgres_store import PostgresStore
from common.server import Supervisor
from common.store import LeaseLost


@pytest.fixture
def postgres():
    url = os.getenv("CLAIMFORGE_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Set CLAIMFORGE_TEST_POSTGRES_URL to a disposable PostgreSQL test database")
    partition = f"test_{uuid4().hex[:12]}"
    store = PostgresStore(url, partition)
    store.migrate()
    return store, partition


def test_postgres_restart_recovers_fenced_lease_and_replays_delivery(postgres):
    store, partition = postgres
    payload = {"env": hero().model_dump(mode="json"), "meta": {}}
    task_id = store.admit(partition, "task", payload)
    code = """
import os
import sys
from common.postgres_store import PostgresStore
db = PostgresStore(os.environ["CLAIMFORGE_TEST_POSTGRES_URL"], sys.argv[1])
owner = db.acquire(sys.argv[2], 1.5)
assert owner
db.save(sys.argv[2], owner, "durable", {"step": 1, "old_owner": owner})
os._exit(9)
"""
    child = subprocess.run([sys.executable, "-c", code, partition, task_id], check=False, timeout=10)
    assert child.returncode == 9
    restarted = PostgresStore(os.environ["CLAIMFORGE_TEST_POSTGRES_URL"], partition)
    checkpoint = json.loads(restarted.checkpoint(task_id, "durable")["value"])
    deadline = time.monotonic() + 5
    while task_id not in restarted.ready() and time.monotonic() < deadline:
        time.sleep(.05)
    owner = restarted.acquire(task_id, 30)
    assert owner and owner != checkpoint["old_owner"]
    assert checkpoint["step"] == 1
    with pytest.raises(LeaseLost):
        store.save(task_id, checkpoint["old_owner"], "stale", {})
    writes = [("finding", "/findings", {"id": "finding"}), ("proposal", "/proposals", {"id": "proposal"})]
    assert not store.finish(task_id, checkpoint["old_owner"], "completed", {}, writes)
    assert restarted.finish(task_id, owner, "completed", {"ok": True}, writes)
    calls = []
    applied = set()

    class API:
        async def request(self, method, path, *, key, data):
            calls.append((path, key))
            if key not in applied and key == "finding":
                applied.add(key)
                raise httpx.ReadTimeout("receiver committed before the disconnect")
            applied.add(key)

    async def replay():
        api = API()
        await Supervisor(SimpleNamespace(store=store, api=api)).deliver_pending()
        assert restarted.pending_deliveries() == []
        await asyncio.sleep(1.1)
        supervisor = Supervisor(SimpleNamespace(store=restarted, api=api))
        await supervisor.deliver_pending()
        await supervisor.deliver_pending()

    asyncio.run(replay())
    assert calls == [("/findings", "finding"), ("/findings", "finding"), ("/proposals", "proposal")]
    assert applied == {"finding", "proposal"}
    assert restarted.pending_deliveries() == []
    assert restarted.get(task_id)["state"] == "completed"


def test_postgres_concurrent_admission_and_delivery_fencing(postgres):
    store, partition = postgres
    payload = {"env": hero().model_dump(mode="json"), "meta": {}}
    with ThreadPoolExecutor(max_workers=8) as pool:
        admitted = list(pool.map(lambda _: store.admit(partition, "shared", payload), range(20)))
        assert len(set(admitted)) == 1
        task_id = admitted[0]
        owners = [owner for owner in pool.map(lambda _: store.acquire(task_id, 30), range(20)) if owner]
        assert len(owners) == 1
    with pytest.raises(ValueError, match="different task input"):
        store.admit(partition, "shared", {**payload, "meta": {"changed": True}})
    assert store.finish(task_id, owners[0], "parked", {"status": "awaiting_documentation"})
    with ThreadPoolExecutor(max_workers=8) as pool:
        resumed = list(pool.map(lambda _: store.resume(task_id, {"documentation_received": ["authorization"]}),
                                range(10)))
    assert resumed.count(True) == 1
    owner = store.acquire(task_id, 30)
    assert json.loads(store.get(task_id)["followup"]) == {"documentation_received": ["authorization"]}
    assert store.finish(task_id, owner, "completed", {}, [("send", "/findings", {})])
    delivery, = store.pending_deliveries()
    assert store.pending_deliveries() == []
    store.delivery_sent("send", owner="stale")
    with store.connect() as db:
        db.execute("UPDATE deliveries SET lease=0 WHERE id=?", ("send",))
    reclaimed, = store.pending_deliveries()
    assert reclaimed["owner"] != delivery["owner"]
    store.delivery_sent("send", owner=delivery["owner"])
    with store.connect() as db:
        assert db.execute("SELECT sent FROM deliveries WHERE id=?", ("send",)).fetchone()["sent"] == 0
    store.delivery_sent("send", owner=reclaimed["owner"])
    assert store.pending_deliveries() == []


def test_live_mode_a2a_process_restart_with_postgres(postgres, tmp_path):
    import socket
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    from common.config import BY_PORT, SERVICES, Service
    from common.envelope import DelegationMeta
    from common.wire import get_task, send

    original = SERVICES["learning"]
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    delivered = {}

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            assert self.headers["Authorization"] == "Bearer test-api"
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            delivered[self.headers["Idempotency-Key"]] = data
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args):
            pass

    receiver = ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
    receiver_thread = Thread(target=receiver.serve_forever, daemon=True)
    receiver_thread.start()
    setup = """
import asyncio
import os
import sys
import uvicorn
from common import runtime, server
from common.runtime import ClaimAgent

class Recoverable(ClaimAgent):
    async def handle(self, env, meta, task_id, updater):
        async def work():
            if os.environ["TEST_PHASE"] == "restart":
                raise AssertionError("Checkpoint was rerun")
            return {"outcome": "documented"}
        data = await updater.step("persisted-work", work)
        if os.environ["TEST_PHASE"] == "first":
            await asyncio.sleep(60)
        return updater.result(data["outcome"])

runtime.LEASE_SECONDS = server.LEASE_SECONDS = 1.5
server.RECONCILE_SECONDS = .1
server.AGENTS["learning"] = Recoverable
uvicorn.run(server.create_app("learning"), port=int(sys.argv[1]), log_level="warning")
"""
    env = dict(os.environ, CLAIMFORGE_MODE="live",
               CLAIMFORGE_A2A_DATABASE_URL=os.environ["CLAIMFORGE_TEST_POSTGRES_URL"].replace(
                   "postgresql://", "postgresql+asyncpg://", 1),
               CLAIMFORGE_LEARNING_WORKER_MESH_TOKEN="test-worker",
               CLAIMFORGE_LEARNING_TOKEN="test-api",
               CLAIMFORGE_LEARNING_URL=f"http://127.0.0.1:{port}",
               CLAIMFORGE_API_URL=f"http://127.0.0.1:{receiver.server_port}",
               CLAIMFORGE_STATE_DIR=str(tmp_path / "unexpected-journal"))
    with pytest.MonkeyPatch.context() as patch, (tmp_path / "agent.log").open("w+") as log:
        patch.setitem(SERVICES, "learning", Service(port, original.skills, original.targets))
        patch.setitem(BY_PORT, port, "learning")
        patch.setenv("CLAIMFORGE_LEARNING_URL", env["CLAIMFORGE_LEARNING_URL"])
        patch.setenv("CLAIMFORGE_LEARNING_WORKER_MESH_TOKEN", "test-worker")
        process = None

        async def start(phase, client):
            child = await asyncio.to_thread(subprocess.Popen, [sys.executable, "-c", setup, str(port)],
                                            env={**env, "TEST_PHASE": phase}, stdout=log, stderr=log)
            try:
                async with asyncio.timeout(8):
                    while True:
                        if child.poll() is not None:
                            log.seek(0)
                            pytest.fail(log.read())
                        try:
                            response = await client.get(f"{env['CLAIMFORGE_LEARNING_URL']}/.well-known/agent-card.json")
                            if response.is_success:
                                return child
                        except httpx.HTTPError:
                            pass
                        await asyncio.sleep(.05)
            except BaseException:
                child.terminate()
                child.wait(timeout=5)
                raise

        async def run():
            nonlocal process
            # The Mesh URL registry is overridden only for this process-level test.
            task_env = hero().model_copy(update={"task_type": "run_benchmark"})
            meta = DelegationMeta(from_agent="learning_worker", case_id=task_env.case_id,
                                  correlation_id=uuid4().hex, idempotency_key=uuid4().hex)
            journal = PostgresStore(os.environ["CLAIMFORGE_TEST_POSTGRES_URL"], "learning")
            async with httpx.AsyncClient(timeout=2) as client:
                process = await start("first", client)
                task = await send(client, "learning", task_env, meta)
                task_id = task["id"]
                async with asyncio.timeout(6):
                    while True:
                        with journal.connect() as db:
                            projection = db.execute(
                                "SELECT sent FROM deliveries WHERE id=?", (f"{task_id}:running",)
                            ).fetchone()
                        if journal.checkpoint(task_id, "persisted-work") and projection and projection["sent"]:
                            break
                        await asyncio.sleep(.05)
                process.kill()
                process.wait(timeout=5)
                process = await start("restart", client)
                assert (await send(client, "learning", task_env, meta))["id"] == task_id
                async with asyncio.timeout(10):
                    while True:
                        done = await get_task(client, "learning", task_id, "learning_worker")
                        if done["status"]["state"] == "TASK_STATE_COMPLETED" and any(
                            data["id"] == task_id and data["status"]["state"] == "TASK_STATE_COMPLETED"
                            for data in delivered.copy().values()
                        ):
                            break
                        assert done["status"]["state"] != "TASK_STATE_FAILED", done
                        await asyncio.sleep(.05)
                assert done["artifacts"][0]["parts"][0]["data"]["outcome"] == "documented"
                assert not (tmp_path / "unexpected-journal").exists()

        try:
            asyncio.run(run())
        finally:
            if process and process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
            receiver.shutdown()
            receiver.server_close()
            receiver_thread.join(timeout=5)
