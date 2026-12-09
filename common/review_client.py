"""Review worker: sends one proposal to the Critic, then to the Validator, over A2A."""
import asyncio
import time

import httpx

from common.envelope import DelegationMeta, TaskEnvelope
from common.wire import get_task, send

TERMINAL = {"TASK_STATE_COMPLETED", "TASK_STATE_FAILED", "TASK_STATE_REJECTED", "TASK_STATE_CANCELED"}


class MeshUnavailable(RuntimeError):
    """The verification agents could not be reached in time; the case is retried, not blocked."""


async def run_task(http, agent, skill, case_id, claim_id, subject, key, timeout=90, sender="review_worker"):
    env = TaskEnvelope(task_type=skill, case_id=case_id, claim_id=claim_id, display_id=case_id, subject=subject)
    meta = DelegationMeta(case_id=case_id, from_agent=sender, correlation_id=case_id,
                          idempotency_key=key, priority=env.priority)
    try:
        task = await send(http, agent, env, meta)
        deadline = time.monotonic() + timeout
        while task["status"]["state"] not in TERMINAL:
            if time.monotonic() > deadline:
                raise MeshUnavailable(f"{agent} did not finish {skill} in {timeout}s")
            await asyncio.sleep(.3)
            task = await get_task(http, agent, task["id"], sender)
    except (httpx.HTTPError, ValueError) as exc:
        raise MeshUnavailable(f"{agent}: {type(exc).__name__}") from exc
    if task["status"]["state"] != "TASK_STATE_COMPLETED":
        error = task.get("metadata", {}).get("error", {})
        raise ValueError(f"{agent} {skill} failed: {error.get('detail', task['status']['state'])}")
    return task["id"], task["artifacts"][0]["parts"][0]["data"]


async def review_proposal_over_mesh(*, case_id, claim_id, raw, findings, hashes, as_of):
    """Critic first (it delegates its concerns to the Validator), then the Validator's final verdict."""
    subject = {"proposal": raw, "findings": findings, "evidence_hashes": hashes, "as_of": as_of}
    key = f"{case_id}:{raw['proposal_id']}"
    async with httpx.AsyncClient(timeout=10) as http:
        critic_task, critic = await run_task(http, "critic", "challenge_proposal", case_id, claim_id,
                                             subject, key + ":critic")
        if critic.get("errors"):
            raise ValueError("Critic could not hand its concerns to the Validator")
        concerns = critic["critique"]["concerns"]
        validator_task, validator = await run_task(http, "validator", "verify_proposal", case_id, claim_id,
                                                   {**subject, "concerns": concerns}, key + ":validator")
    return {"proposal": raw, "critique": critic["critique"], "verification": validator["verification"],
            "agents": {"critic_task": critic_task, "validator_task": validator_task,
                       "concern_checks": critic["concern_checks"]}}
