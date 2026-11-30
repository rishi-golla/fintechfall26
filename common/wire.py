import os
from uuid import uuid4

from a2a.helpers import new_data_message
from a2a.types import Role
from google.protobuf.json_format import MessageToDict

from common.config import SERVICES


def mesh_headers(agent):
    token = os.getenv(f"CLAIMFORGE_{agent.upper()}_MESH_TOKEN", "")
    return {"Authorization": f"Bearer {token}"} if token else {}


async def rpc(http, agent, method, params, sender="router"):
    request = {"jsonrpc": "2.0", "id": uuid4().hex, "method": method, "params": params}
    response = await http.post(SERVICES[agent].url + "/", json=request, headers=mesh_headers(sender))
    response.raise_for_status()
    payload = response.json()
    if "error" in payload:
        raise RPCError(payload["error"]["message"], payload["error"].get("data", {}).get("code", "rpc_error"))
    return payload["result"]


class RPCError(ValueError):
    def __init__(self, detail, code):
        super().__init__(detail)
        self.code = code


async def send(http, agent, env, meta, task_id=None, followup=None):
    message = new_data_message(
        followup if task_id else env.model_dump(mode="json"), context_id=env.case_id,
        task_id=task_id, role=Role.ROLE_USER,
    )
    message.metadata.update(meta.model_dump(mode="json"))
    return (await rpc(http, agent, "SendMessage", {"message": MessageToDict(message)},
                      meta.from_agent))["task"]


async def get_task(http, agent, task_id, sender="router"):
    return await rpc(http, agent, "GetTask", {"id": task_id}, sender)
