"""Fixed HTTP tool routes and validated arguments shared by fixture and live execution."""
import asyncio
import os
from datetime import date
from typing import Annotated

from pydantic import Field, StringConstraints, create_model

from common.config import fixture_mode
from common.envelope import Contract

Identifier = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_.:-]{1,100}$")]
Query = Annotated[str, StringConstraints(min_length=1, max_length=500)]
Codes = Annotated[list[Identifier], Field(max_length=50)]

TOOLS = {}


def register(agent, name, path, **fields):
    schema = create_model(name, __base__=Contract,
                          **{key: (annotation, ...) for key, annotation in fields.items()})
    TOOLS[name] = (agent, path, schema)


register("coverage", "get_eligibility", "/tools/eligibility", member=Identifier, dos=date)
register("coverage", "get_coverage_order", "/tools/coverage-order", member=Identifier, dos=date)
register("coverage", "get_authorizations", "/tools/authorizations", member=Identifier, cpt=Identifier, dos=date)
register("coverage", "get_payer_policy", "/policies", payer=Identifier, cpt=Identifier)
register("coverage", "search_policy_text", "/tools/policy-search", q=Query, payer=Identifier)
register("coverage", "check_dx_coverage", "/tools/dx-coverage", payer=Identifier, cpt=Identifier, icd_list=Codes)
register("audit", "get_contract_rate", "/tools/contract-rate", payer=Identifier, cpt=Identifier, dos=date)
register("audit", "recompute_line", "/tools/recompute-line", claim_line_id=Identifier)
register("audit", "find_duplicates", "/tools/duplicates", claim_line_id=Identifier)
register("audit", "check_ncci_ptp", "/tools/ncci-ptp", code_a=Identifier, code_b=Identifier)
register("audit", "check_mue", "/tools/mue", cpt=Identifier, units=Annotated[int, Field(ge=1, le=10000)])
register("audit", "reconcile_remit", "/tools/reconcile-remit", claim_id=Identifier)
register("evidence", "list_documents", "/claims/{claim_id}/documents", claim_id=Identifier)
register("evidence", "get_document", "/documents/{doc_id}", doc_id=Identifier)
register("evidence", "find_span", "/documents/{doc_id}/spans", doc_id=Identifier, query=Query)
register("evidence", "check_packet", "/tools/documentation-packet", claim_id=Identifier, required_kinds=Codes)
register("evidence", "request_documentation", "/tools/documentation-requests",
         claim_id=Identifier, kind=Identifier, reason=Query)


class ClaimsAPI:
    def __init__(self, agent, http):
        self.agent = agent
        self.http = http
        self.base = os.getenv("CLAIMFORGE_API_URL", "http://127.0.0.1:8000").rstrip("/")
        self.token = os.getenv(f"CLAIMFORGE_{agent.upper()}_TOKEN", "")

    async def request(self, method, path, *, params=None, data=None, key=None, scope=None):
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        if scope:
            headers["X-Claim-ID"] = scope
        if key:
            headers["Idempotency-Key"] = key
        response = await self.http.request(method, self.base + path, params=params, json=data,
                                           headers=headers)
        response.raise_for_status()
        return response.json() if response.content else {}

    async def tool(self, name, arguments, env, key):
        owner, path, schema = TOOLS[name]
        if owner != self.agent:
            raise ValueError("Tool is outside agent allowlist")
        args = schema.model_validate(arguments).model_dump(mode="json")
        if "claim_id" in args and args["claim_id"] != env.claim_id:
            raise ValueError("Tool claim is outside task scope")
        lines = env.subject.get("claim_line_ids", [])
        if "claim_line_id" in args and args["claim_line_id"] not in lines:
            raise ValueError("Tool line is outside task scope")
        for field, subject_key in (("payer", "payer_id"), ("member", "member_id"), ("dos", "dos")):
            if field in args and args[field] != env.subject.get(subject_key):
                raise ValueError(f"Tool {field} is outside task scope")
        if fixture_mode() and os.getenv("CLAIMFORGE_TOOL_SOURCE", "fixture") == "fixture":
            from common.fixtures import tool_result
            if name == "recompute_line":
                await asyncio.sleep(float(os.getenv("CLAIMFORGE_FIXTURE_AUDIT_DELAY", "0")))
            return tool_result(name, args, env)
        for field in ("claim_id", "doc_id"):
            if "{" + field + "}" in path:
                path = path.format(**{field: args.pop(field)})
        if name == "request_documentation":
            request_key = f"{env.case_id}:{env.claim_id}:documentation:{args['kind']}"
            return await self.request("POST", path, data=args, key=request_key, scope=env.claim_id)
        return await self.request("GET", path, params=args, scope=env.claim_id)
