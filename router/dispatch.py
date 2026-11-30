"""First-hop A2A dispatch. Call from the routing outbox consumer."""
from common.envelope import DelegationMeta, TaskEnvelope
from common.wire import send


async def dispatch(http, envelope: TaskEnvelope, screen_version: str):
    if envelope.task_type != "investigate_case":
        raise ValueError("The router dispatches investigate_case only")
    meta = DelegationMeta(case_id=envelope.case_id, from_agent="router",
                          correlation_id=envelope.case_id, priority=envelope.priority,
                          idempotency_key=f"{envelope.case_id}:{screen_version}")
    return await send(http, "resolution", envelope, meta)
