"""A2A 1.x JSON-RPC service and durable execution supervisor."""
import asyncio
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from hmac import compare_digest
from pathlib import Path
from uuid import uuid4

import httpx
from a2a.helpers import new_data_artifact
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    Message,
    Role,
    Task,
    TaskState,
    TaskStatus,
)
from google.protobuf.json_format import MessageToDict, ParseDict, ParseError
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from common.config import LEASE_SECONDS, RECONCILE_SECONDS, SERVICES, fixture_mode
from common.controls import validate_proposal_total
from common.envelope import DelegationMeta, ResultArtifact, TaskEnvelope
from common.investigation import Audit, Coverage, Evidence, Resolution
from common.lessons import LearningAgent
from common.policy_refs import validate_policy_references
from common.review_agents import CriticAgent, ValidatorAgent
from common.provider import OpenAIProvider, trace
from common.runtime import ClaimAgent, Park, Refused, Run, guard, stable_id
from common.store import LeaseLost, Store
from common.tools import ClaimsAPI
from common.wire import get_task

logger = logging.getLogger(__name__)
AGENTS = {"coverage": Coverage, "audit": Audit, "evidence": Evidence, "resolution": Resolution,
          "validator": ValidatorAgent, "critic": CriticAgent,
          "learning": LearningAgent}
STATES = {
    "queued": ("SUBMITTED", "queued"), "running": ("WORKING", "investigating"),
    "parked": ("INPUT_REQUIRED", None), "completed": ("COMPLETED", "proposed"),
    "failed": ("FAILED", "failed"),
}


def card(agent):
    service = SERVICES[agent]
    return AgentCard(
        name=agent, description=f"ClaimForge {agent} agent", version="1.0.0",
        supported_interfaces=[AgentInterface(url=service.url + "/", protocol_binding="JSONRPC",
                                             protocol_version="1.0")],
        capabilities=AgentCapabilities(),
        default_input_modes=["application/json"], default_output_modes=["application/json"],
        skills=[AgentSkill(id=skill, name=skill.replace("_", " ").title(), description=skill.replace("_", " "),
                           tags=["claims", agent]) for skill in service.skills],
    )


def view(store, row):
    payload = json.loads(row["payload"])
    context = store.checkpoint(row["id"], "context")
    status, business = STATES[row["state"]]
    meta = payload["meta"]
    metadata = {"skill": payload["env"]["task_type"], "business_status": business,
                "visited": meta["visited"], "correlation_id": meta["correlation_id"],
                "parent_task_id": meta["parent_task_id"]}
    if context:
        data = json.loads(context["value"])
        metadata.update(instr_version=data["instr_version"], memory_ids=data["memory_ids"],
                        learning_status=data.get("learning_status", {}))
    artifacts = []
    if row["state"] == "parked":
        metadata.update(json.loads(row["waiting"]))
        metadata["business_status"] = metadata.pop("status")
        metadata.pop("parked_at", None)
    if row["result"]:
        data = json.loads(row["result"])
        if row["state"] == "completed":
            artifacts.append(new_data_artifact("claim-investigation-result", data,
                                               media_type="application/json", artifact_id=row["id"]))
            if plan := store.checkpoint(row["id"], "resolution_plan"):
                artifacts.append(new_data_artifact("claim-resolution-plan", json.loads(plan["value"]),
                                                   media_type="application/json",
                                                   artifact_id=stable_id(row["id"], "resolution-plan")))
                metadata["review_handoff_pending"] = True
            if data["outcome"] != "proposed":
                metadata["business_status"] = "investigating"
        else:
            metadata["error"] = data
    task = Task(id=row["id"], context_id=payload["env"]["case_id"], metadata=metadata,
                status=TaskStatus(state=TaskState.Value("TASK_STATE_" + status)), artifacts=artifacts)
    return task


class Supervisor:
    def __init__(self, agent, sdk_store=None):
        self.agent = agent
        self.store = agent.store
        self.workers = {}
        self.sdk_store = sdk_store

    async def deliver_pending(self):
        blocked = set()
        for delivery in await self.store.call(self.store.pending_deliveries):
            if delivery["task_id"] in blocked:
                continue
            try:
                payload = json.loads(delivery["payload"])
                if self.sdk_store and delivery["path"] == "/tasks":
                    from a2a.server.context import ServerCallContext
                    await self.sdk_store.save(ParseDict(payload, Task()), ServerCallContext())
                await self.agent.api.request("POST", delivery["path"], key=delivery["id"], data=payload)
            except Exception as exc:  # noqa: BLE001 - The SDK and API are independent delivery sinks.
                logger.warning("Task write queued for retry (%s)", type(exc).__name__)
                blocked.add(delivery["task_id"])
                await self.store.call(self.store.defer_delivery, delivery["id"], delivery["failures"], owner=dict(delivery).get("owner"))
            else:
                await self.store.call(self.store.delivery_sent, delivery["id"], owner=dict(delivery).get("owner"))

    def start(self, task_id):
        if task_id not in self.workers:
            worker = asyncio.create_task(self.execute(task_id))
            self.workers[task_id] = worker
            worker.add_done_callback(lambda finished: self.workers.pop(task_id, None))

    async def heartbeat(self, task_id, owner, worker):
        while True:
            await asyncio.sleep(LEASE_SECONDS / 3)
            if not await self.store.call(self.store.renew, task_id, owner, LEASE_SECONDS):
                worker.cancel()
                return

    async def execute(self, task_id):
        owner = await self.store.call(self.store.acquire, task_id, LEASE_SECONDS)
        if owner is None:
            return
        heartbeat = asyncio.create_task(self.heartbeat(task_id, owner, asyncio.current_task()))
        row = await self.store.call(self.store.get, task_id)
        payload = json.loads(row["payload"])
        env = TaskEnvelope.model_validate(payload["env"])
        meta = DelegationMeta.model_validate(payload["meta"])
        run = Run(self.agent, env, meta, task_id, owner, json.loads(row["followup"] or "{}"))
        state = None
        deliveries = []
        try:
            async def deadline():
                return time.time() + env.deadline_s

            expires = await run.step("task_deadline", deadline)
            async with asyncio.timeout(max(0, expires - time.time())):
                run.context = await run.step("context", lambda: self.agent.context(env))
                if not fixture_mode():
                    snapshot = MessageToDict(await self.store.call(view, self.store, await self.store.call(self.store.get, task_id)))
                    await self.store.call(self.store.stage_delivery, task_id, f"{task_id}:running", "/tasks", snapshot, owner=owner)
                async def investigate():
                    with trace(task_id, env.case_id, self.agent.name, run.context["instr_version"]):
                        artifact = await self.agent.handle(env, meta, task_id, run)
                        await validate_policy_references(self.agent.api, env, artifact.findings, run.step)
                    return artifact.model_dump(mode="json")

                result = ResultArtifact.model_validate(await run.step("result", investigate))
                if result.proposal:
                    validate_proposal_total(result.proposal, result.findings)
                if not fixture_mode():
                    deliveries.extend((finding.finding_id, "/findings", finding.model_dump(mode="json"))
                                      for finding in result.findings if finding.agent == self.agent.name)
                    if result.proposal and not await self.store.call(self.store.checkpoint, task_id, "resolution_plan"):
                        deliveries.append((result.proposal.proposal_id, "/proposals",
                                           result.proposal.model_dump(mode="json")))
                state, data = "completed", result.model_dump(mode="json")
        except Park as exc:
            state, data = "parked", {**exc.data, "parked_at": time.time()}
        except LeaseLost:
            pass
        except Exception as exc:  # noqa: BLE001 - Task boundary emits a sanitized failure.
            logger.error("Task %s failed (%s)", task_id, type(exc).__name__)
            code = "timeout" if isinstance(exc, TimeoutError) else "investigation_failed"
            state, data = "failed", {"code": code, "detail": type(exc).__name__}
        finally:
            heartbeat.cancel()
            await asyncio.gather(heartbeat, return_exceptions=True)
        if state:
            if not fixture_mode() and state != "completed":
                deliveries.clear()
            if not fixture_mode():
                field = "waiting" if state == "parked" else "result"
                projected = {**dict(await self.store.call(self.store.get, task_id)), "state": state, field: json.dumps(data)}
                snapshot = MessageToDict(await self.store.call(view, self.store, projected))
                delivery_key = stable_id(task_id, state, json.dumps(data, sort_keys=True))
                deliveries.insert(0, (delivery_key, "/tasks", snapshot))
            await self.store.call(self.store.finish, task_id, owner, state, data, deliveries)

    async def reconcile(self):
        while True:
            try:
                for task_id in await self.store.call(self.store.ready):
                    self.start(task_id)
                await asyncio.gather(*(self.check_parked(row) for row in await self.store.call(self.store.parked)))
                if not fixture_mode():
                    await self.deliver_pending()
                    for event in await self.store.call(self.store.pending_events):
                        try:
                            await self.agent.publish_event(event["id"], event["kind"], json.loads(event["payload"]))
                        except httpx.HTTPError:
                            logger.warning("Event %s remains queued", event["id"])
                            break
            except Exception as exc:  # noqa: BLE001 - Retry transient journal failures on the next cycle.
                logger.error("Reconciliation interrupted (%s)", type(exc).__name__)
            await asyncio.sleep(RECONCILE_SECONDS)

    async def check_parked(self, row):
        waiting = json.loads(row["waiting"])
        data = None
        if waiting["status"] == "awaiting_other_agent" and time.time() >= waiting["deadline"]:
            data = {"child_timed_out": waiting["task_id"]}
        elif waiting["status"] == "awaiting_other_agent":
            try:
                task = await get_task(self.agent.http, waiting["agent"], waiting["task_id"], self.agent.name)
                if task["status"]["state"] in {"TASK_STATE_COMPLETED", "TASK_STATE_FAILED",
                                               "TASK_STATE_CANCELED", "TASK_STATE_REJECTED"}:
                    data = {"child_completed": waiting["task_id"]}
            except (ValueError, httpx.HTTPError):
                return
        elif fixture_mode():
            delay = float(os.getenv("CLAIMFORGE_FIXTURE_DOCUMENT_DELAY", "0"))
            if delay > 0 and time.time() >= waiting["parked_at"] + delay:
                data = {"documentation_received": waiting["required_kinds"]}
        if data and await self.store.call(self.store.resume, row["id"], data):
            self.start(row["id"])


def authenticate(request, sender):
    if fixture_mode():
        return
    token = os.getenv(f"CLAIMFORGE_{sender.upper()}_MESH_TOKEN")
    if not token or not compare_digest(request.headers.get("Authorization", ""), f"Bearer {token}"):
        raise Refused("Mesh authentication failed")


def create_app(name):
    @asynccontextmanager
    async def lifespan(app):
        async with httpx.AsyncClient(timeout=4, limits=httpx.Limits(max_connections=128)) as client:
            if fixture_mode():
                directory = Path(os.getenv("CLAIMFORGE_STATE_DIR", ".claimforge"))
                store = Store(directory / f"{name}.sqlite3")
            else:
                from common.postgres_store import PostgresStore

                store = PostgresStore(os.environ["CLAIMFORGE_A2A_DATABASE_URL"], name)
                await asyncio.to_thread(store.migrate)
            agent = AGENTS.get(name, ClaimAgent)(
                name, store, ClaimsAPI(name, client), client,
                OpenAIProvider(name, client) if not fixture_mode() and name in {"coverage", "audit", "evidence"} else None,
            )
            engine = None
            sdk_store = None
            if not fixture_mode():
                from a2a.server.tasks import DatabaseTaskStore
                from sqlalchemy import text
                from sqlalchemy.ext.asyncio import create_async_engine
                engine = create_async_engine(os.environ["CLAIMFORGE_A2A_DATABASE_URL"],
                                             connect_args={"server_settings": {"search_path": "a2a"}})
                sdk_store = DatabaseTaskStore(engine)
                async with engine.begin() as schema_lock:
                    await schema_lock.execute(text("SELECT pg_advisory_xact_lock(hashtext('claimforge_a2a_sdk'))"))
                    await sdk_store.initialize()
            supervisor = Supervisor(agent, sdk_store)
            app.state.runtime = supervisor
            reconciler = asyncio.create_task(supervisor.reconcile())
            try:
                yield
            finally:
                tasks = [reconciler, *supervisor.workers.values()]
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                if engine:
                    await engine.dispose()

    async def get_card(request):
        data = MessageToDict(card(name))
        data["capabilities"] = {"streaming": False, "pushNotifications": False}
        return JSONResponse(data)

    async def status(request):
        store = request.app.state.runtime.store
        return JSONResponse({"agent": name, **await store.call(store.status)})

    async def jsonrpc(request):
        supervisor = request.app.state.runtime
        store = supervisor.store
        call_id = None
        body = {}
        error_code = -32602
        code = "invalid_params"
        meta = None
        try:
            body = await request.json()
            if not isinstance(body, dict) or body.get("jsonrpc") != "2.0":
                error_code = -32600
                raise ValueError("Invalid JSON-RPC request")
            call_id = body.get("id")
            method, params = body.get("method"), body.get("params", {})
            if method == "SendMessage":
                message = ParseDict(params["message"], Message())
                if message.role != Role.ROLE_USER or not message.message_id:
                    raise ValueError("Expected an identified user-role message")
                raw = MessageToDict(message)
                meta = DelegationMeta.model_validate(raw["metadata"])
                authenticate(request, meta.from_agent)
                if len(raw.get("parts", [])) != 1:
                    raise ValueError("Expected one data part")
                payload = raw["parts"][0]["data"]
                if message.task_id:
                    row = await store.call(store.get, message.task_id)
                    if row is None:
                        error_code = -32001
                        raise ValueError("Task not found")
                    env = TaskEnvelope.model_validate(json.loads(row["payload"])["env"])
                    if message.context_id != env.case_id or meta.case_id != env.case_id:
                        raise Refused("Follow-up context mismatch")
                    if meta.from_agent != "document_desk" or name != "evidence":
                        raise Refused("Only the document desk can resume an Evidence task")
                    received = payload.get("documentation_received")
                    waiting = json.loads(row["waiting"] or "{}")
                    if not isinstance(received, list) or not received or any(
                        not isinstance(kind, str) or kind not in waiting.get("required_kinds", [])
                        for kind in received
                    ):
                        raise ValueError("Invalid documentation follow-up")
                    if await store.call(store.resume, message.task_id, payload):
                        supervisor.start(message.task_id)
                    task_id = message.task_id
                else:
                    env = TaskEnvelope.model_validate(payload)
                    if message.context_id and message.context_id != env.case_id:
                        raise Refused("Message context does not match case")
                    guard(name, meta, env)
                    if meta.parent_task_id:
                        try:
                            parent = await get_task(supervisor.agent.http, meta.from_agent,
                                                    meta.parent_task_id, name)
                        except ValueError as exc:
                            raise Refused("Parent task cannot be resolved") from exc
                        ancestry = parent.get("metadata", {})
                        if (meta.causation_id != meta.parent_task_id
                                or meta.idempotency_key != f"{meta.parent_task_id}:{env.task_type}"
                                or parent["contextId"] != env.case_id
                                or ancestry.get("correlation_id") != meta.correlation_id
                                or [*ancestry.get("visited", []), meta.from_agent] != meta.visited):
                            raise Refused("Delegation ancestry does not match parent task")
                    task_id = await store.call(store.admit, name, meta.idempotency_key, {
                        "env": env.model_dump(mode="json"), "meta": meta.model_dump(mode="json"),
                    })
                    supervisor.start(task_id)
                result = {"task": MessageToDict(await store.call(view, store, await store.call(store.get, task_id)))}
            elif method == "GetTask":
                if not fixture_mode():
                    bearer = request.headers.get("Authorization", "")
                    if not any((token := os.getenv(f"CLAIMFORGE_{sender.upper()}_MESH_TOKEN"))
                               and compare_digest(bearer, "Bearer " + token)
                               for sender in (*SERVICES, "router", "review_worker", "learning_worker", "document_desk")):
                        raise Refused("Mesh authentication failed")
                row = await store.call(store.get, params["id"])
                if row is None:
                    error_code = -32001
                    raise ValueError("Task not found")
                result = MessageToDict(await store.call(view, store, row))
            else:
                error_code = -32601
                raise ValueError("Method not found")
            return JSONResponse({"jsonrpc": "2.0", "id": call_id, "result": result})
        except httpx.HTTPError:
            return JSONResponse({"jsonrpc": "2.0", "id": call_id,
                                 "error": {"code": -32000, "message": "Parent service unavailable"}}, status_code=503)
        except Refused as exc:
            code = "policy_deny"
            await supervisor.agent.event(uuid4().hex, code, {
                "detail": str(exc), "agent": name, "case_id": meta.case_id if meta else None,
                "parent_task_id": meta.parent_task_id if meta else None,
            })
            message = str(exc)
        except (ValueError, ValidationError, KeyError, TypeError, ParseError):
            message = "Task not found" if error_code == -32001 else "Invalid JSON-RPC request or parameters"
        return JSONResponse({"jsonrpc": "2.0", "id": call_id,
                             "error": {"code": error_code, "message": message, "data": {"code": code}}})

    return Starlette(routes=[Route("/.well-known/agent-card.json", get_card),
                             Route("/status", status),
                             Route("/", jsonrpc, methods=["POST"])], lifespan=lifespan)


def serve(name):
    import uvicorn
    uvicorn.run(create_app(name), host=os.getenv("CLAIMFORGE_BIND", "127.0.0.1"),
                port=SERVICES[name].port)
