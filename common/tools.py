"""Fixed HTTP tool routes and validated arguments shared by fixture and live execution."""
import asyncio
import os
from datetime import date
from decimal import Decimal
from typing import Annotated

import httpx
from pydantic import Field, StrictInt, StringConstraints, create_model

from common.config import fixture_mode
from common.envelope import Contract
from common.tool_results import RESULTS, ClaimRemitSnapshot, RemitSnapshot

Identifier = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,99}$")]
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
register("audit", "check_mue", "/tools/mue", cpt=Identifier, units=Annotated[StrictInt, Field(ge=1, le=10000)])
register("audit", "reconcile_remit", "/claims/{claim_id}/remits", claim_id=Identifier)
register("evidence", "list_documents", "/claims/{claim_id}/documents", claim_id=Identifier)
register("evidence", "get_document", "/documents/{doc_id}", doc_id=Identifier)
register("evidence", "find_span", "/documents/{doc_id}/spans", doc_id=Identifier, query=Query)
register("evidence", "check_packet", "/tools/documentation-packet", claim_id=Identifier, required_kinds=Codes)
register("validator", "get_review_sources", "/tools/review-sources", claim_id=Identifier)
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
        attempts = 3 if method == "GET" or key else 1
        for attempt in range(attempts):
            try:
                response = await self.http.request(method, self.base + path, params=params, json=data,
                                                   headers=headers, timeout=4)
                response.raise_for_status()
                return response.json() if response.content else {}
            except httpx.HTTPStatusError as exc:
                if attempt + 1 == attempts or exc.response.status_code not in {429, 502, 503, 504}:
                    raise
            except (httpx.NetworkError, httpx.TimeoutException):
                if attempt + 1 == attempts:
                    raise
            await asyncio.sleep(.25 * 2 ** attempt)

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
            result = tool_result(name, args, env)
        else:
            # Stand-in for model/tool latency in fixture mode so agent work is visible in the dashboard.
            await asyncio.sleep(float(os.getenv("CLAIMFORGE_TOOL_LATENCY", "0")))
            result = await self.fetch_tool(name, path, args, env)
        if name == "find_span" and result == {}:
            return {}
        result = RESULTS[name].model_validate(result).model_dump(mode="json", exclude_none=True)
        if result.get("claim_id", env.claim_id) != env.claim_id or any(
            item.get("claim_id", env.claim_id) != env.claim_id for item in result.get("documents", [])
        ):
            raise ValueError("Tool returned a record outside the claim")
        if name == "get_document" and result["doc_id"] != args["doc_id"]:
            raise ValueError("Tool returned a different document")
        if name == "find_span" and result["ref"].split("#")[0] != args["doc_id"]:
            raise ValueError("Tool returned a citation for a different document")
        return result

    async def fetch_tool(self, name, path, args, env):
        if name == "reconcile_remit":
            return await self.reconcile_remittance(env)
        args = dict(args)
        for field in ("claim_id", "doc_id"):
            if "{" + field + "}" in path:
                path = path.format(**{field: args.pop(field)})
        if name == "request_documentation":
            request_key = f"{env.case_id}:{env.claim_id}:documentation:{args['kind']}"
            return await self.request("POST", path, data=args, key=request_key, scope=env.claim_id)
        return await self.request("GET", path, params=args, scope=env.claim_id)


    async def reconcile_remittance(self, env):
        claim_id = env.claim_id
        claim, remit = await asyncio.gather(
            self.request("GET", f"/claims/{claim_id}"), self.request("GET", f"/claims/{claim_id}/remits")
        )
        if "payer_id" in claim:
            def cents(value):
                amount = Decimal(str(value)) * 100
                if not amount.is_finite() or amount != amount.to_integral_value():
                    raise ValueError("Invalid decimal dollar amount")
                return int(amount)
            claim = {"claim_id": claim.get("claim_id", claim.get("id")), "lines": [
                {"id": line["id"], "paid": None if line["paid"] is None else cents(line["paid"]),
                 "patient": cents(line["patient_responsibility"])} for line in claim["lines"]]}
            remit = {"claim_id": remit["claim_id"], "lines": [
                {"claim_line_id": line["claim_line_id"], "paid_cents": cents(line["paid"]),
                 "patient_responsibility_cents": cents(line["patient_responsibility"])}
                for line in remit["lines"]]}
        source = ClaimRemitSnapshot.model_validate(claim)
        remittance = RemitSnapshot.model_validate(remit)
        if source.claim_id != claim_id or remittance.claim_id != claim_id:
            raise ValueError("Remittance references a different claim")
        authorized = set(env.subject.get("claim_line_ids", []))
        remit_by_line = {line.claim_line_id: line for line in remittance.lines}
        claims_by_line = {line.id: line for line in source.lines}
        if len(remit_by_line) != len(remittance.lines) or len(claims_by_line) != len(source.lines):
            raise ValueError("Duplicate remittance or claim line")
        discrepancies = []
        for line_id in sorted(authorized):
            line, actual = claims_by_line.get(line_id), remit_by_line.get(line_id)
            if line is None and actual is not None:
                discrepancies.append({"claim_line_id": line_id, "kind": "unexpected_remit",
                                      "expected": None, "actual": str(Decimal(actual.paid_cents) / 100)})
            if line is None:
                continue
            if actual is None and line.paid is not None:
                discrepancies.append({"claim_line_id": line_id, "kind": "missing_remit",
                                      "expected": str(Decimal(line.paid) / 100), "actual": None})
            if actual is None:
                continue
            for kind, expected, received in (
                ("payment", line.paid, actual.paid_cents),
                ("patient_responsibility", line.patient, actual.patient_responsibility_cents),
                ("allowed", line.allowed_cents, actual.allowed_cents),
            ):
                if expected is not None and received is not None and expected != received:
                    discrepancies.append({"claim_line_id": line_id, "kind": kind,
                                          "expected": str(Decimal(expected) / 100),
                                          "actual": str(Decimal(received) / 100)})
        return {"claim_id": claim_id, "discrepancies": discrepancies}
