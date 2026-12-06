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
from common.envelope import DelegationMeta, ResultArtifact, TaskEnvelope
from common.investigation import Audit, Coverage, Evidence, Resolution
from common.provider import OpenAIProvider, trace
from common.runtime import ClaimAgent, Park, Refused, Run, guard
from common.store import LeaseLost, Store
from common.tools import ClaimsAPI
from common.wire import get_task

logger = logging.getLogger(__name__)
AGENTS = {"coverage": Coverage, "audit": Audit, "evidence": Evidence, "resolution": Resolution}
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
        metadata.update(instr_version=data["instr_version"], memory_ids=data["memory_ids"])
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

    async def project(self, task_id, state):
        task = view(self.store, self.store.get(task_id))
        if self.sdk_store:
            from a2a.server.context import ServerCallContext
            await self.sdk_store.save(task, ServerCallContext())
        if not fixture_mode():
            await self.agent.api.request("POST", "/tasks", data=MessageToDict(task),
                                         key=f"{task_id}:{state}")

    def start(self, task_id):
        if task_id not in self.workers:
            worker = asyncio.create_task(self.execute(task_id))
            self.workers[task_id] = worker
            worker.add_done_callback(lambda finished: self.workers.pop(task_id, None))

    async def heartbeat(self, task_id, owner, worker):
        while True:
            await asyncio.sleep(LEASE_SECONDS / 3)
            if not self.store.renew(task_id, owner, LEASE_SECONDS):
                worker.cancel()
                return

    async def execute(self, task_id):
        owner = self.store.acquire(task_id, LEASE_SECONDS)
        if owner is None:
            return
        heartbeat = asyncio.create_task(self.heartbeat(task_id, owner, asyncio.current_task()))
        row = self.store.get(task_id)
        payload = json.loads(row["payload"])
        env = TaskEnvelope.model_validate(payload["env"])
        meta = DelegationMeta.model_validate(payload["meta"])
        run = Run(self.agent, env, meta, task_id, owner, json.loads(row["followup"] or "{}"))
        state = None
        try:
            async with asyncio.timeout(env.deadline_s):
                run.context = await run.step("context", lambda: self.agent.context(env))
                await self.project(task_id, "running")
                async def investigate():
                    with trace(env.case_id, self.agent.name, run.context["instr_version"]):
                        artifact = await self.agent.handle(env, meta, task_id, run)
                    return artifact.model_dump(mode="json")

                result = ResultArtifact.model_validate(await run.step("result", investigate))
                if not fixture_mode():
                    if self.agent.name != "resolution":
                        for finding in result.findings:
                            await self.agent.api.request("POST", "/findings", data=finding.model_dump(mode="json"),
                                                         key=finding.finding_id)
                    if result.proposal:
                        await self.agent.api.request("POST", "/proposals",
                                                     data=result.proposal.model_dump(mode="json"),
                                                     key=result.proposal.proposal_id)
                state, data = "completed", result.model_dump(mode="json")
        except Park as exc:
            state, data = "parked", {**exc.data, "parked_at": time.time()}
        except LeaseLost:
            pass
        except Exception as exc:
            logger.exception("Task %s failed", task_id)
            code = "timeout" if isinstance(exc, TimeoutError) else "investigation_failed"
            state, data = "failed", {"code": code, "detail": type(exc).__name__}
        finally:
            heartbeat.cancel()
            await asyncio.gather(heartbeat, return_exceptions=True)
        if state:
            self.store.finish(task_id, owner, state, data)
            try:
                await self.project(task_id, state)
            except Exception:
                logger.exception("Task projection failed for %s", task_id)

    async def reconcile(self):
        while True:
            for task_id in self.store.ready():
                self.start(task_id)
            await asyncio.gather(*(self.check_parked(row) for row in self.store.parked()))
            if not fixture_mode():
                for event in self.store.pending_events():
                    try:
                        await self.agent.publish_event(event["id"], event["kind"], json.loads(event["payload"]))
                    except httpx.HTTPError:
                        logger.warning("Event %s remains queued", event["id"])
                        break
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
        if data and self.store.resume(row["id"], data):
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
            directory = Path(os.getenv("CLAIMFORGE_STATE_DIR", ".claimforge"))
            agent = AGENTS.get(name, ClaimAgent)(
                name, Store(directory / f"{name}.sqlite3"), ClaimsAPI(name, client), client,
                OpenAIProvider(name, client) if not fixture_mode() and name in {"coverage", "audit", "evidence"} else None,
            )
            engine = None
            sdk_store = None
            if not fixture_mode():
                from a2a.server.tasks import DatabaseTaskStore
                from sqlalchemy.ext.asyncio import create_async_engine
                engine = create_async_engine(os.environ["CLAIMFORGE_A2A_DATABASE_URL"],
                                             connect_args={"server_settings": {"search_path": "a2a"}})
                sdk_store = DatabaseTaskStore(engine)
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
                    row = store.get(message.task_id)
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
                    if store.resume(message.task_id, payload):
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
                        if (parent["contextId"] != env.case_id or ancestry.get("correlation_id") != meta.correlation_id
                                or [*ancestry.get("visited", []), meta.from_agent] != meta.visited):
                            raise Refused("Delegation ancestry does not match parent task")
                    task_id = store.admit(name, meta.idempotency_key, {
                        "env": env.model_dump(mode="json"), "meta": meta.model_dump(mode="json"),
                    })
                    supervisor.start(task_id)
                result = {"task": MessageToDict(view(store, store.get(task_id)))}
            elif method == "GetTask":
                if not fixture_mode():
                    bearer = request.headers.get("Authorization", "")
                    if not any((token := os.getenv(f"CLAIMFORGE_{sender.upper()}_MESH_TOKEN"))
                               and compare_digest(bearer, "Bearer " + token)
                               for sender in (*SERVICES, "router", "review_worker", "learning_worker", "document_desk")):
                        raise Refused("Mesh authentication failed")
                row = store.get(params["id"])
                if row is None:
                    error_code = -32001
                    raise ValueError("Task not found")
                result = MessageToDict(view(store, row))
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
                             Route("/", jsonrpc, methods=["POST"])], lifespan=lifespan)


def serve(name):
    import uvicorn
    uvicorn.run(create_app(name), host=os.getenv("CLAIMFORGE_BIND", "127.0.0.1"),
                port=SERVICES[name].port)
