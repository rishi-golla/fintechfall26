import asyncio
import json
import logging
import os
import time
from collections.abc import Awaitable, Callable
from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from typing import Literal
from uuid import NAMESPACE_URL, uuid5

import httpx
from pydantic import BaseModel, Field

from common.config import (
    LEASE_SECONDS,
    MAX_DEPTH,
    MAX_FANOUT,
    SERVICES,
    SKILLS,
    fixture_mode,
    skill_timeout,
)
from common.envelope import (
    DelegationMeta,
    Finding,
    MemoryScope,
    ResultArtifact,
    TaskEnvelope,
    TaskError,
)
from common.provider import select_tools, span
from common.store import LeaseLost
from common.tools import TOOLS
from common.wire import RPCError, get_task, send

logger = logging.getLogger(__name__)


class ActiveInstructions(BaseModel):
    version: str
    instructions: str


class RecalledMemory(BaseModel):
    memory_id: str
    scope: MemoryScope = Field(default_factory=MemoryScope)
    tool_hint: str | None = None
    lesson: str | None = None  # drafted by the Learning agent from check results only


class MemoryResponse(BaseModel):
    memories: list[RecalledMemory]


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
        if any(a not in SERVICES or b not in SERVICES[a].targets for a, b in pairwise(chain)):
            raise Refused("Delegation is outside the allowlist")
    elif path or target not in {"resolution", "validator", "critic", "learning"}:
        raise Refused("Invalid first hop")
    elif meta.from_agent != (
        "learning_worker" if target == "learning" else
        "review_worker" if target in {"validator", "critic"} or env.task_type == "reinvestigate_case"
        else "router"
    ):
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
        row = await self.agent.store.call(self.agent.store.checkpoint, self.task_id, name)
        if row:
            return json.loads(row["value"])
        if not await self.agent.store.call(self.agent.store.renew, self.task_id, self.owner, LEASE_SECONDS):
            raise LeaseLost(self.task_id)
        result = await operation()
        await self.agent.store.call(self.agent.store.save, self.task_id, self.owner, name, result)
        return result

    async def tool(self, name, **args):
        digest = sha256(json.dumps(args, default=str, sort_keys=True).encode()).hexdigest()
        stage = f"tool:{name}:{digest}"

        async def execute():
            with span(name, "tool"):
                return await self.agent.api.tool(name, args, self.env, f"{self.task_id}:{stage}")

        return await self.step(stage, execute)

    async def choose_tools(self, offered, *, stage, required=(), labels=None):
        if self.agent.provider:
            self.model_stage = stage
            self.model_option_labels = labels or {}
            selected = await select_tools(self, self.agent.provider, offered)
        else:
            selected = {}
            required = offered
        for name in required:
            for index, args in enumerate(offered[name]):
                if (name, index) not in selected:
                    selected[name, index] = await self.tool(name, **args)
        return {name: [selected[name, index] for index in range(len(options))
                       if (name, index) in selected]
                for name, options in offered.items()}

    async def delegate(self, skill, envelope, mode: Literal["await", "park", "fanout"] = "await"):
        if mode not in {"await", "park", "fanout"}:
            raise ValueError("Unknown delegation mode")
        if mode == "fanout":
            skills = tuple(skill)
            if len(skills) > MAX_FANOUT or len(set(skills)) != len(skills):
                await self.agent.event(self.task_id + ":fanout", "policy_deny",
                                       {"case_id": self.env.case_id, "detail": "Fanout exceeds guard"})
                return [TaskError(code="policy_deny", detail="Invalid fanout")]
            results = await asyncio.gather(*(self.delegate(item, skill[item] if isinstance(skill, dict) else envelope)
                                             for item in skills),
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
            if isinstance(exc, Refused):
                code = "policy_deny"
            elif isinstance(exc, TimeoutError):
                code = "timeout"
            else:
                code = getattr(exc, "code", "child_unavailable")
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

    def finding(self, line, kind, rationale, *, finding_key=None, **fields):
        identity = (self.task_id, line, kind, finding_key) if finding_key else (self.task_id, line, kind)
        return Finding(finding_id=stable_id(*identity), case_id=self.env.case_id,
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
        await self.store.call(self.store.event, key, kind, payload)
        if not fixture_mode():
            try:
                await self.publish_event(key, kind, payload)
            except httpx.HTTPError:
                logger.warning("Event %s queued for delivery", key)

    async def publish_event(self, key, kind, payload):
        path = "/delegation-edges" if kind == "delegation_edge" else "/audit/events"
        await self.api.request("POST", path, data={"kind": kind, **payload}, key=key)
        await self.store.call(self.store.sent, key)

    async def learning_context(self, path, params=None):
        try:
            return await self.api.request("GET", path, params=params) if params else await self.api.request("GET", path)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in {404, 503}:
                raise
        except (httpx.TimeoutException, httpx.NetworkError):
            pass
        logger.warning("Learning context unavailable for %s", self.name)
        return None

    async def context(self, env):
        agent_dir = Path(__file__).resolve().parents[1] / "agents" / self.name
        instructions = (agent_dir / "instructions.md").read_text()
        knowledge = "\n".join(path.read_text() for path in sorted((agent_dir / "knowledge").glob("*.md")))
        local_instructions = instructions
        version = instructions.splitlines()[0].removeprefix("# Version ").strip()
        memories = []
        permitted = set()
        status = {}
        if (not fixture_mode() or os.getenv("CLAIMFORGE_TOOL_SOURCE") == "api") and self.name in {"coverage", "audit", "evidence", "resolution"}:
            active = await self.learning_context(f"/learning/instructions/{self.name}")
            status["instructions"] = "active" if active else "local"
            if active:
                publication = ActiveInstructions.model_validate(active)
                version, instructions = publication.version, publication.instructions
            scopes = {key: env.subject[key] for key in ("payer_id", "cpt", "carc") if key in env.subject}
            recalled = await self.learning_context("/learning/memory", {
                **scopes, "agent": self.name, "skill": env.task_type, "top_k": 5,
                "q": " ".join([env.task_type, *map(str, scopes.values())]),
            })
            status["memory"] = "available" if recalled is not None else "unavailable"
            permitted = {name for name, (owner, _, _) in TOOLS.items() if owner == self.name}
            if recalled is not None:
                scope = {**scopes, "skill": env.task_type}
                eligible = [(memory, memory.scope.model_dump(exclude_none=True))
                            for memory in MemoryResponse.model_validate(recalled).memories]
                compatible = [(memory, len(fields)) for memory, fields in eligible
                              if all(scope.get(key) == value for key, value in fields.items())]
                ranked = sorted(compatible, key=lambda item: -item[1])
                memories = list({memory.memory_id: memory for memory, _ in reversed(ranked)}.values())[::-1][:5]
        # Remote prose can contain patient data. Only recognized tool suggestions cross the boundary.
        active_hints = sorted({line.removeprefix("Prefer tool: ") for line in instructions.splitlines()
                               if line.startswith("Prefer tool: ")
                               and line.removeprefix("Prefer tool: ") in permitted})
        learned = [line for line in instructions.splitlines() if line.startswith("Learned: ")]
        learned += ["Lesson: " + item.lesson for item in memories if item.lesson]
        memory_hints = list(dict.fromkeys(item.tool_hint for item in memories if item.tool_hint in permitted))
        return {"instr_version": version, "trusted_guidance": local_instructions + "\n" + knowledge
                + "\nActive instruction tool preferences: " + ", ".join(active_hints)
                + "".join("\n" + line for line in learned),
                "memory_hints": memory_hints, "memory_ids": [item.memory_id for item in memories], "learning_status": status}

    async def handle(self, env: TaskEnvelope, meta: DelegationMeta, task_id: str,
                     updater: Run) -> ResultArtifact:
        return updater.result("not_implemented")
