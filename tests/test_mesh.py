import asyncio
import json
import os
import socket
import sqlite3
import subprocess
import sys
import time

from a2a.types import AgentCard
from google.protobuf.json_format import ParseDict
import httpx
from pydantic import ValidationError
import pytest

from common.config import SERVICES
from common.envelope import DelegationMeta
from common.fixtures import hero
from common.provider import ModelDone, ToolChoice, select_tools
from common.wire import RPCError, get_task, send
from router.dispatch import dispatch


@pytest.fixture
def mesh(monkeypatch, tmp_path):
    from common.config import BY_PORT, Service
    children = {}
    logs = []
    for name, old in list(SERVICES.items()):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        monkeypatch.setitem(SERVICES, name, Service(port, old.skills, old.targets))
        monkeypatch.setitem(BY_PORT, port, name)
        monkeypatch.setenv(f"CLAIMFORGE_{name.upper()}_URL", f"http://127.0.0.1:{port}")
    monkeypatch.setenv("CLAIMFORGE_MODE", "fixture")
    monkeypatch.setenv("CLAIMFORGE_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("CLAIMFORGE_FIXTURE_AUDIT_DELAY", "1.2")

    def start(name):
        log = (tmp_path / f"{name}.log").open("ab")
        logs.append(log)
        children[name] = subprocess.Popen(
            [sys.executable, "-c",
             "import sys, uvicorn; from common.server import create_app; "
             "uvicorn.run(create_app(sys.argv[1]), port=int(sys.argv[2]), log_level='warning')",
             name, str(SERVICES[name].port)], stdout=log, stderr=log,
        )

    def ready(name):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            try:
                if httpx.get(SERVICES[name].url + "/.well-known/agent-card.json", timeout=.3).is_success:
                    return
            except httpx.HTTPError:
                time.sleep(.05)
        pytest.fail((tmp_path / f"{name}.log").read_text())

    try:
        for name in SERVICES:
            start(name)
        for name in SERVICES:
            ready(name)
        yield tmp_path, children, start, ready
    finally:
        for process in children.values():
            if process.poll() is None:
                process.terminate()
        for process in children.values():
            process.wait(timeout=10)
        for log in logs:
            log.close()


def journal(folder, agent, query):
    with sqlite3.connect(folder / f"{agent}.sqlite3") as db:
        return db.execute(query).fetchall()


async def wait_for(http, agent, task_id, state, seconds=40):
    async with asyncio.timeout(seconds):
        while True:
            task = await get_task(http, agent, task_id)
            if task["status"]["state"] == f"TASK_STATE_{state}":
                return task
            assert task["status"]["state"] != "TASK_STATE_FAILED", task
            await asyncio.sleep(.1)


def test_cards_hero_and_guards(mesh):
    folder, *_ = mesh

    async def run():
        async with httpx.AsyncClient() as http:
            for agent, service in SERVICES.items():
                response = await http.get(service.url + "/.well-known/agent-card.json")
                card = ParseDict(response.json(), AgentCard())
                assert {item.id for item in card.skills} == set(service.skills)
                assert card.supported_interfaces[0].protocol_version == "1.0"
            env = hero()
            first = await dispatch(http, env, "1")
            assert first["id"] == (await dispatch(http, env, "1"))["id"]
            final = await wait_for(http, "resolution", first["id"], "COMPLETED")
            result = final["artifacts"][0]["parts"][0]["data"]
            assert result["proposal"]["action"] == "appeal"
            assert result["proposal"]["expected_recovery_usd"] == "5458.12"
            completed = []
            for agent in ("coverage", "audit", "evidence", "resolution"):
                completed += journal(folder, agent, "SELECT payload, result FROM tasks WHERE state='completed'")
            assert len(completed) >= 5
            assert all(json.loads(payload)["env"]["case_id"] == env.case_id and json.loads(result)
                       for payload, result in completed)
            for sender, path, depth in [
                ("coverage", ["coverage"], 1),
                ("audit", ["evidence", "audit"], 2),
                ("coverage", ["resolution", "audit", "critic", "coverage"], 4),
            ]:
                meta = DelegationMeta(case_id=env.case_id, from_agent=sender, visited=path, delegation_depth=depth,
                                      idempotency_key=f"refuse:{depth}", correlation_id=env.case_id,
                                      parent_task_id="forged")
                # Coverage -> Audit is outside the allowlist; Audit -> Evidence cycles.
                target, skill = ("audit", "recalculate_reimbursement") if depth == 1 else ("evidence", "gather_evidence")
                with pytest.raises(RPCError, match="allowlist|cycle|depth") as refused:
                    await send(http, target, env.model_copy(update={"task_type": skill}), meta)
                assert refused.value.code == "policy_deny"
            assert sum(len(journal(folder, agent, "SELECT id FROM events WHERE kind='policy_deny'"))
                       for agent in ("audit", "evidence")) == 3

            corrected = await dispatch(http, hero("CASE-CORRECT", fixture_corrected_claim=True), "1")
            correction = await wait_for(http, "resolution", corrected["id"], "COMPLETED")
            proposal = correction["artifacts"][0]["parts"][0]["data"]["proposal"]
            assert proposal["action"] == "corrected_claim"
            assert proposal["draft"]["delta"][0]["evidence_ref"].startswith("DOC-")

            retry = env.model_copy(update={"task_type": "reinvestigate_case", "subject": {
                **env.subject, "attempt": 2, "failed_checks": [{"skill": "recalculate_reimbursement",
                                                                 "claim_line_id": "LINE-42-B"}],
            }})
            review = DelegationMeta(case_id=env.case_id, from_agent="review_worker",
                                    correlation_id=env.case_id, idempotency_key="review:2")
            retry_task = await send(http, "resolution", retry, review)
            retried = await wait_for(http, "resolution", retry_task["id"], "COMPLETED")
            findings = retried["artifacts"][0]["parts"][0]["data"]["findings"]
            assert [(item["agent"], item["claim_line_id"]) for item in findings] == [("audit", "LINE-42-B")]

    asyncio.run(run())


def test_crash_recovery(mesh):
    folder, children, start, ready = mesh

    async def run():
        async with httpx.AsyncClient() as http:
            root = await dispatch(http, hero(), "1")
            async with asyncio.timeout(12):
                while not journal(folder, "audit", "SELECT id FROM tasks WHERE state='running'"):
                    await asyncio.sleep(.04)
            children["audit"].kill()
            children["audit"].wait()
            start("audit")
            ready("audit")
            await wait_for(http, "resolution", root["id"], "COMPLETED")
            assert journal(folder, "audit", "SELECT state FROM tasks") == [("completed",)]

    asyncio.run(run())


def test_concurrent_and_parked(mesh):
    folder, *_ = mesh

    async def run():
        async with httpx.AsyncClient() as http:
            env = hero("CASE-PARK", missing_document=True)
            parked_root = await dispatch(http, env, "1")
            cases = await asyncio.gather(*(dispatch(http, hero(f"CASE-LOAD-{i}"), "1") for i in range(20)))
            async with asyncio.timeout(15):
                while True:
                    rows = journal(folder, "evidence", "SELECT id, payload FROM tasks WHERE state='parked'")
                    parked = [task_id for task_id, payload in rows if json.loads(payload)["env"]["case_id"] == env.case_id]
                    if len(parked) >= 2:
                        break
                    await asyncio.sleep(.1)
            await asyncio.gather(*(wait_for(http, "resolution", item["id"], "COMPLETED") for item in cases))
            meta = DelegationMeta(case_id=env.case_id, from_agent="document_desk", correlation_id=env.case_id,
                                  idempotency_key="doc-arrived")
            for task_id in parked:
                await send(http, "evidence", env, meta, task_id, {"documentation_received": ["authorization"]})
                await wait_for(http, "evidence", task_id, "COMPLETED")
            await wait_for(http, "resolution", parked_root["id"], "COMPLETED")

    asyncio.run(run())


def test_model_money_and_phi():
    with pytest.raises(ValidationError):
        ModelDone.model_validate({"complete": True, "amount_usd": 1000})
    with pytest.raises(ValidationError):
        ToolChoice.model_validate({"option": 0, "amount_usd": 1000})

    class FakeProvider:
        async def turn(self, messages, tools, remaining):
            body = json.dumps(messages)
            for pii in ("Jane Example", "1990-03-02", "10 Main Street"):
                assert pii not in body
            return {"content": '{"complete":true}'}, 100

    class Run:
        env = hero(patient_name="Jane Example", dob="1990-03-02", address="10 Main Street")

        async def step(self, name, execute):
            return await execute()

    asyncio.run(select_tools(Run(), FakeProvider(), {"list_documents": [{"claim_id": "CLM-10423"}]}))
