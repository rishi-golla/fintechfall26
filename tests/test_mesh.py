import asyncio
import json
import socket
import sqlite3
import subprocess
import sys
import time
from decimal import Decimal

import httpx
import pytest
from a2a.types import AgentCard
from google.protobuf.json_format import ParseDict
from pydantic import ValidationError

from common.config import SERVICES
from common.controls import citation_query
from common.envelope import DelegationMeta
from common.fixtures import fixture_documents, hero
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
             ("import sys, uvicorn; from common.server import create_app; "
              "uvicorn.run(create_app(sys.argv[1]), port=int(sys.argv[2]), log_level='warning')"),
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
            plan = final["artifacts"][1]["parts"][0]["data"]
            assert plan["expected_recovery_usd"] == "5458.12"
            actions = {item["action"]: item for item in plan["proposals"]}
            assert actions["appeal"]["claim_line_ids"] == ["LINE-42-A"]
            assert Decimal(actions["appeal"]["expected_recovery_usd"]) == Decimal(5420)
            assert actions["payment_dispute"]["claim_line_ids"] == ["LINE-42-B"]
            assert actions["payment_dispute"]["expected_recovery_usd"] == "38.12"
            assert not set(actions["appeal"]["finding_ids"]) & set(actions["payment_dispute"]["finding_ids"])
            assert final["metadata"]["review_handoff_pending"] is True
            assert any("P-003" in item for item in result["recommended_next"])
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

            forged = DelegationMeta(case_id=env.case_id, from_agent="resolution",
                                    parent_task_id=first["id"], causation_id=first["id"],
                                    visited=["resolution"], delegation_depth=1,
                                    correlation_id="forged-correlation",
                                    idempotency_key=f"{first['id']}:gather_evidence")
            with pytest.raises(RPCError, match="ancestry"):
                await send(http, "evidence", env.model_copy(update={"task_type": "gather_evidence"}), forged)

            corrected = await dispatch(http, hero("CASE-CORRECT", fixture_corrected_claim=True), "1")
            correction = await wait_for(http, "resolution", corrected["id"], "COMPLETED")
            proposal = correction["artifacts"][0]["parts"][0]["data"]["proposal"]
            assert proposal["action"] == "corrected_claim"
            assert proposal["draft"]["delta"][0]["evidence_ref"].startswith("DOC-")

            retry = env.model_copy(update={"task_type": "reinvestigate_case", "subject": {
                **env.subject, "attempt": 2, "previous_proposal_id": result["proposal"]["proposal_id"],
                "verified_finding_ids": [item["finding_id"] for item in result["findings"]
                                         if item["claim_line_id"] == "LINE-42-A"],
                "failed_checks": [{"skill": "recalculate_reimbursement",
                                                                 "claim_line_id": "LINE-42-B"}],
            }})
            review = DelegationMeta(case_id=env.case_id, from_agent="review_worker",
                                    correlation_id=env.case_id, idempotency_key="review:2")
            retry_task = await send(http, "resolution", retry, review)
            retried = await wait_for(http, "resolution", retry_task["id"], "COMPLETED")
            findings = retried["artifacts"][0]["parts"][0]["data"]["findings"]
            assert [(item["agent"], item["claim_line_id"]) for item in findings
                    if item["claim_line_id"] == "LINE-42-B"] == [("audit", "LINE-42-B")]
            assert [item for item in findings if item["claim_line_id"] == "LINE-42-A"] == [
                item for item in result["findings"] if item["claim_line_id"] == "LINE-42-A"]
            assert retried["artifacts"][0]["parts"][0]["data"]["proposal"]["expected_recovery_usd"] == "5458.12"
            assert journal(folder, "resolution",
                           f"SELECT COUNT(*) FROM events WHERE kind='delegation_edge' "
                           f"AND json_extract(payload,'$.parent_task_id')='{retry_task['id']}'") == [(1,)]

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
            final = await wait_for(http, "resolution", root["id"], "COMPLETED")
            assert journal(folder, "audit", "SELECT state FROM tasks") == [("completed",)]
            assert len(journal(folder, "resolution", "SELECT id FROM tasks")) == 1
            data = final["artifacts"][0]["parts"][0]["data"]
            assert len({finding["finding_id"] for finding in data["findings"]}) == len(data["findings"])
            assert data["proposal"]["expected_recovery_usd"] == "5458.12"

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


def test_scenario_actions(mesh):
    def scenario(carc, reasons, *, units=1, paid="0", companions=(), **subject):
        return hero(
            f"CASE-SCENARIO-{subject.pop('label')}", carc=carc, screen_reasons=reasons,
            claim_line_ids=["LINE-SCENARIO", *(item["id"] for item in companions)], required_kinds=[], cpt="80053",
            lines=[{"id": "LINE-SCENARIO", "cpt": "80053", "carc": carc,
                    "units": units, "rate": "100", "paid": paid}, *companions], **subject,
        )

    def sourced(kind, text, field, value, support):
        ref = f"DOC-SCENARIO#p1:0-{len(text)}"
        return {"documents": [{"doc_id": "DOC-SCENARIO", "kind": kind, "text": text}],
                "documented_deltas": [{"claim_line_id": "LINE-SCENARIO", "field": field,
                                       "value": value, "support": support, "evidence_ref": ref}]}

    receipt = "Submission accepted 2026-09-02."
    coverage_text = "Alternate payer coverage effective on the date of service."
    abn_text = "Signed ABN for CLM-10423: noncovered procedure."
    alternate_workings = {"rate": "80", "units": 1, "patient_responsibility": "5",
                          "expected": "75", "paid": "0", "variance": "75", "tolerance": "5"}
    cases = [
        (scenario("50", ["r-06"], label="A01", diagnosis_covered=False,
                  documents=[{"doc_id": "DOC-ABN", "kind": "abn", "text": abn_text}],
                  abn_ref=f"DOC-ABN#p1:0-{len(abn_text)}"), "bill_patient"),
        (scenario("", ["reconcile_remittance"], label="A02", paid="100",
                  remit_discrepancies=[{"claim_line_id": "LINE-SCENARIO", "kind": "payment",
                                        "expected": "100", "actual": "99"}]), "escalate"),
        (scenario("", ["documentation"], label="A03", paid="100",
                  inconsistent_documents=["requisition"]), "request_more_info"),
        (scenario("197", ["r-05"], label="S01"), "appeal"),
        (scenario("50", ["r-06"], label="S02", covered_codes=["E11.9"],
                  **sourced("requisition", "Documented diagnosis E11.9.", "icd10", "E11.9", "requisition")),
         "corrected_claim"),
        (scenario("", ["r-02"], label="S03", paid="61.88"), "payment_dispute"),
        (scenario("97", ["r-04"], label="S04", incorrect_bundling=True,
                  companions=[{"id": "LINE-COMPANION", "cpt": "85025", "carc": "",
                               "units": 1, "rate": "40", "paid": "40"}],
                  **sourced("result", "Distinct specimen for LINE-SCENARIO: serum.", "modifier", "59",
                            "distinct_specimen")), "corrected_claim"),
        (scenario("18", ["r-07"], label="S05",
                  **sourced("result", "Repeat test for LINE-SCENARIO: collected at 08:00 and 12:00.",
                            "modifier", "91", "repeat_test")), "corrected_claim"),
        (scenario("29", ["r-08"], label="S06",
                  documents=[{"doc_id": "DOC-SCENARIO", "kind": "submission_receipt", "text": receipt}],
                  timely_submission={"submitted": "2026-09-02", "deadline": "2026-09-30",
                                     "evidence_ref": f"DOC-SCENARIO#p1:0-{len(receipt)}"}), "appeal"),
        (scenario("27", ["r-09"], label="S07", eligible=False, payer_order="secondary",
                  documents=[{"doc_id": "DOC-COB", "kind": "coverage", "text": coverage_text}],
                  coverage_refs=[f"DOC-COB#p1:0-{len(coverage_text)}"],
                  secondary_recovery={"LINE-SCENARIO": alternate_workings}), "bill_secondary"),
        (scenario("151", ["mue"], label="S08", units=11), "accept_denial"),
        (scenario("27", ["r-09"], label="D01", eligible=False, payer_order="none"), "accept_denial"),
        (scenario("18", ["r-07"], label="D02", duplicate_lines=["LINE-SCENARIO"]), "accept_denial"),
        (scenario("50", ["r-06"], label="D03", diagnosis_covered=False,
                  **sourced("requisition", "Documented diagnosis R69.", "icd10", "E11.9", "requisition")),
         "accept_denial"),
        (scenario("197", ["r-05"], label="D04", filing_deadline="2026-10-01"), "accept_denial"),
    ]

    expectations = {
        "A01": ("correct_denial", "0", "0", "DOC-ABN"),
        "A02": ("coding_edit", "0", "0", None),
        "A03": ("missing_documentation", "0", "0", None),
        "S01": ("improper_denial", "100", "100", "DOC-AUTH-42"),
        "S02": ("lab_billing_error", "100", "100", "DOC-SCENARIO"),
        "S03": ("underpayment", "38.12", "38.12", "DOC-REMIT-LINE-SCENARIO"),
        "S04": ("lab_billing_error", "100", "100", "DOC-SCENARIO"),
        "S05": ("lab_billing_error", "100", "100", "DOC-SCENARIO"),
        "S06": ("improper_denial", "100", "100", "DOC-SCENARIO"),
        "S07": ("eligibility_issue", "75", "75", "DOC-COB"),
        "S08": ("coding_edit", "0", "0", "DOC-REMIT-LINE-SCENARIO"),
        "D01": ("eligibility_issue", "0", "0", None),
        "D02": ("lab_billing_error", "0", "0", "DOC-REMIT-LINE-SCENARIO"),
        "D03": ("correct_denial", "0", "0", None),
        "D04": ("improper_denial", "100", "0", "DOC-AUTH-42"),
    }

    async def run():
        async with httpx.AsyncClient() as http:
            roots = await asyncio.gather(*(dispatch(http, env, "1") for env, _ in cases))
            for root, (env, action) in zip(roots, cases, strict=True):
                final = await wait_for(http, "resolution", root["id"], "COMPLETED")
                artifact = final["artifacts"][0]["parts"][0]["data"]
                proposal = artifact["proposal"]
                assert proposal["action"] == action, (env.case_id, artifact)
                kind, amount, recovery, doc_id = expectations[env.case_id.rsplit("-", 1)[1]]
                assert Decimal(proposal["expected_recovery_usd"]) == Decimal(recovery)
                finding, = [item for item in artifact["findings"] if item["kind"] == kind]
                assert finding["claim_line_id"] == "LINE-SCENARIO"
                assert Decimal(finding["amount_usd"]) == Decimal(amount)
                assert finding["finding_id"] in proposal["finding_ids"]
                if env.case_id.endswith("S04"):
                    assert any(item["kind"] == "coding_edit" and item["claim_line_id"] == "LINE-SCENARIO"
                               for item in artifact["findings"])
                if env.case_id.endswith("A02"):
                    discrepancy, = finding["workings"]["discrepancies"]
                    assert (discrepancy["expected"], discrepancy["actual"]) == ("100", "99")
                sources = {doc["doc_id"]: doc for doc in fixture_documents(env)}
                if doc_id:
                    assert any(ref.split("#")[0] == doc_id for ref in finding["evidence_refs"])
                for ref in finding["evidence_refs"]:
                    assert citation_query(sources[ref.split("#")[0]], ref)

    asyncio.run(run())
