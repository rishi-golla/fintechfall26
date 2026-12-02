import asyncio
from collections.abc import Awaitable, Callable
from hashlib import sha256
import json
import logging
import time
from pathlib import Path
from typing import Literal
from uuid import NAMESPACE_URL, uuid5

import httpx

from common.config import LEASE_SECONDS, MAX_DEPTH, MAX_FANOUT, SERVICES, SKILLS, fixture_mode, skill_timeout
from common.envelope import DelegationMeta, Finding, ResultArtifact, TaskEnvelope, TaskError
from common.provider import select_tools, span
from common.store import LeaseLost
from common.wire import RPCError, get_task, send

logger = logging.getLogger(__name__)


class Park(Exception):
    def __init__(self, status, **data):
        self.data = {"status": status, **data}


class Refused(ValueError):
    pass


def stable_id(*parts):
    return str(uuid5(NAMESPACE_URL, ":".join(parts)))


def guard(target, meta, env):
    if meta.case_id != env.case_id or meta.priority != env.priority:
        raise Refused("Task and delegation metadata disagree")
    if SKILLS.get(env.task_type) != target:
        raise Refused("Skill does not belong to receiving agent")
    path = meta.visited
    if meta.delegation_depth > MAX_DEPTH:
        raise Refused("Delegation depth exceeds 3")
    if len(path) != len(set(path)) or target in path:
        raise Refused("Delegation cycle")
    if len(path) != meta.delegation_depth:
        raise Refused("Visited list does not match depth")
    if meta.parent_task_id:
        if not path or path[-1] != meta.from_agent:
            raise Refused("Visited list does not match parent")
        chain = [*path, target]
        if any(a not in SERVICES or b not in SERVICES[a].targets for a, b in zip(chain, chain[1:])):
            raise Refused("Delegation is outside the allowlist")
    elif path or target not in {"resolution", "validator", "critic", "learning"}:
        raise Refused("Invalid first hop")
    elif meta.from_agent not in {"router", "review_worker", "learning_worker"}:
        raise Refused("Invalid first-hop sender")


class Run:
    def __init__(self, agent, env, meta, task_id, owner, followup):
        self.agent = agent
        self.env = env
        self.meta = meta
        self.task_id = task_id
        self.owner = owner
        self.followup = followup or {}
        self.context = None
        self.targets = set()

    async def step(self, name: str, operation: Callable[[], Awaitable]):
        row = self.agent.store.checkpoint(self.task_id, name)
        if row:
            return json.loads(row["value"])
        if not self.agent.store.renew(self.task_id, self.owner, LEASE_SECONDS):
            raise LeaseLost(self.task_id)
        result = await operation()
        self.agent.store.save(self.task_id, self.owner, name, result)
        return result

    async def tool(self, name, **args):
        digest = sha256(json.dumps(args, default=str, sort_keys=True).encode()).hexdigest()
        stage = f"tool:{name}:{digest}"

        async def execute():
            with span(name, "tool"):
                return await self.agent.api.tool(name, args, self.env, f"{self.task_id}:{stage}")

        return await self.step(stage, execute)

    async def choose_tools(self, offered):
        if self.agent.provider:
            await select_tools(self, self.agent.provider, offered)

    async def delegate(self, skill, envelope, mode: Literal["await", "park", "fanout"] = "await"):
        if mode not in {"await", "park", "fanout"}:
            raise ValueError("Unknown delegation mode")
        if mode == "fanout":
            skills = tuple(skill)
            if len(skills) > MAX_FANOUT or len(set(skills)) != len(skills):
                await self.agent.event(self.task_id + ":fanout", "policy_deny",
                                       {"case_id": self.env.case_id, "detail": "Fanout exceeds guard"})
                return [TaskError(code="policy_deny", detail="Invalid fanout")]
            results = await asyncio.gather(*(self.delegate(item, envelope) for item in skills),
                                           return_exceptions=True)
            for item in results:
                if isinstance(item, BaseException):
                    raise item
            return results
        target = SKILLS.get(skill)
        env = envelope.model_copy(update={"task_type": skill})
        key = f"{self.task_id}:{skill}"
        meta = DelegationMeta(case_id=env.case_id, from_agent=self.agent.name, parent_task_id=self.task_id,
                              correlation_id=self.meta.correlation_id, causation_id=self.task_id,
                              delegation_depth=self.meta.delegation_depth + 1,
                              visited=[*self.meta.visited, self.agent.name], idempotency_key=key,
                              priority=env.priority)
        edge = {"case_id": env.case_id, "parent_task_id": self.task_id, "from_agent": self.agent.name,
                "to_agent": target, "skill": skill, "mode": mode, "idempotency_key": key}
        try:
            if env.case_id != self.env.case_id:
                raise Refused("Delegation cannot change context")
            if skill not in self.targets and len(self.targets) >= MAX_FANOUT:
                raise Refused("Fanout exceeds 3")
            guard(target, meta, env)
            self.targets.add(skill)
            async def set_deadline():
                return time.time() + min(skill_timeout(skill), env.deadline_s)

            deadline = await self.step(f"deadline:{skill}", set_deadline)
            async with asyncio.timeout(max(0, deadline - time.time())):
                async def admit():
                    return await self.child_rpc(lambda: send(self.agent.http, target, env, meta))
                task = await self.step(f"delegate:{skill}", admit)
                task_id = task["id"]
                await self.agent.event(key, "delegation_edge", {**edge, "child_task_id": task_id})
                task = await self.child_rpc(lambda: get_task(self.agent.http, target, task_id, self.agent.name))
                while True:
                    state = task["status"]["state"]
                    if state == "TASK_STATE_COMPLETED":
                        return ResultArtifact.model_validate(task["artifacts"][0]["parts"][0]["data"])
                    if state in {"TASK_STATE_FAILED", "TASK_STATE_REJECTED", "TASK_STATE_CANCELED"}:
                        data = task.get("metadata", {}).get("error", {})
                        return TaskError(code=data.get("code", "child_failed"),
                                         detail=data.get("detail", state), skill=skill, task_id=task_id)
                    if mode == "park" or state == "TASK_STATE_INPUT_REQUIRED":
                        raise Park("awaiting_other_agent", agent=target, task_id=task_id, deadline=deadline)
                    await asyncio.sleep(.15)
                    task = await self.child_rpc(lambda: get_task(self.agent.http, target, task_id, self.agent.name))
        except (Refused, RPCError, httpx.HTTPError, TimeoutError) as exc:
            code = "policy_deny" if isinstance(exc, Refused) else getattr(exc, "code", "child_unavailable")
            error = TaskError(code=code, detail=str(exc) or "Delegation timed out", skill=skill)
            await self.agent.event(key + ":error", "delegation_edge", {**edge, "error": error.model_dump()})
            await self.agent.event(key + ":refusal", code, {**edge, "detail": error.detail})
            return error

    async def child_rpc(self, operation):
        for attempt in range(5):
            try:
                return await operation()
            except (httpx.NetworkError, httpx.TimeoutException, httpx.HTTPStatusError):
                if attempt == 4:
                    raise
                await asyncio.sleep(.25 * 2 ** attempt)

    def finding(self, line, kind, rationale, **fields):
        return Finding(finding_id=stable_id(self.task_id, line, kind), case_id=self.env.case_id,
                       claim_line_id=line, agent=self.agent.name, kind=kind, rationale=rationale,
                       instr_version=self.context["instr_version"], memory_ids=self.context["memory_ids"],
                       **fields)

    def result(self, outcome, findings=(), *, evidence_refs=(), **fields):
        return ResultArtifact(
            outcome=outcome, findings=list(findings), model_used=self.agent.model_used,
            instr_version=self.context["instr_version"], memory_ids=self.context["memory_ids"],
            policy_ids=sorted({ref.split("#")[0] for item in findings for ref in item.policy_refs}),
            evidence_refs=sorted(set(evidence_refs) | {ref for item in findings for ref in item.evidence_refs}),
            **fields,
        )


class ClaimAgent:
    def __init__(self, name, store, api, http, provider=None):
        self.name = name
        self.store = store
        self.api = api
        self.http = http
        self.provider = provider
        self.model_used = provider.model if provider else "deterministic"

    async def event(self, key, kind, payload):
        self.store.event(key, kind, payload)
        if not fixture_mode():
            try:
                await self.publish_event(key, kind, payload)
            except httpx.HTTPError:
                logger.warning("Event %s queued for delivery", key)

    async def publish_event(self, key, kind, payload):
        path = "/delegation-edges" if kind == "delegation_edge" else "/audit/events"
        await self.api.request("POST", path, data={"kind": kind, **payload}, key=key)
        self.store.sent(key)

    async def context(self, env):
        instructions = (Path(__file__).resolve().parents[1] / "agents" / self.name / "instructions.md").read_text()
        version = instructions.splitlines()[0].removeprefix("# Version ").strip()
        memories = []
        if not fixture_mode() and self.name in {"coverage", "audit", "evidence", "resolution"}:
            active = await self.api.request("GET", f"/learning/instructions/{self.name}")
            if active:
                version, instructions = active["version"], active["instructions"]
            scopes = {key: env.subject[key] for key in ("payer_id", "cpt", "carc") if key in env.subject}
            recalled = await self.api.request("GET", "/learning/memory", params={
                **scopes, "agent": self.name, "skill": env.task_type, "top_k": 5,
                "q": " ".join([env.task_type, *map(str, scopes.values())]),
            })
            memories = recalled.get("memories", [])[:5]
        return {"instr_version": version, "instructions": instructions,
                "memories": memories, "memory_ids": [item["memory_id"] for item in memories]}

    async def handle(self, env: TaskEnvelope, meta: DelegationMeta, task_id: str,
                     updater: Run) -> ResultArtifact:
        return updater.result("not_implemented")
