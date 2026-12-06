"""Resolve cited policy sections independently of investigation tool responses."""
import os
from datetime import date
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, TypeAdapter, model_validator

from common.config import fixture_mode
from common.envelope import FindingKind
from common.tool_results import PolicyRef

PolicyId = Annotated[str, StringConstraints(pattern=r"^POL-[A-Za-z0-9_-]+$")]


class PolicySection(BaseModel):
    finding_kinds: set[FindingKind] = Field(min_length=1)
    effective_from: date | None = None
    effective_through: date | None = None
    cpts: set[str] = Field(default_factory=set)
    carcs: set[str] = Field(default_factory=set)


class PolicyRecord(BaseModel):
    policy_id: PolicyId
    payer_id: str
    effective_from: date
    effective_through: date | None = None
    sections: dict[str, PolicySection] = Field(min_length=1)

    @model_validator(mode="after")
    def check_intervals(self):
        if self.effective_through and self.effective_from > self.effective_through:
            raise ValueError("Invalid policy effective interval")
        for section in self.sections.values():
            if (section.effective_from and section.effective_through
                    and section.effective_from > section.effective_through):
                raise ValueError("Invalid section effective interval")
        return self


class ClaimPolicyLine(BaseModel):
    id: str
    cpt: str
    carc: str | None = None


class ClaimPolicyContext(BaseModel):
    claim_id: str
    payer: str
    dos: date
    lines: list[ClaimPolicyLine]


def effective(dos, start, end):
    return (start is None or start <= dos) and (end is None or dos <= end)


async def validate_policy_references(api, env, findings, load=None):
    """Fail closed on missing, mismatched, inapplicable or unsupported citations."""
    adapter = TypeAdapter(PolicyRef)
    catalog = {}
    lines = {line["id"]: line for line in env.subject.get("lines", [])}
    source = None
    source_lines = {}
    if not fixture_mode() and any(finding.policy_refs for finding in findings):
        claim_id = TypeAdapter(Annotated[str, StringConstraints(pattern=r"^CLM-[A-Za-z0-9_-]+$")]).validate_python(
            env.claim_id
        )

        async def fetch_claim():
            raw = await api.request("GET", f"/claims/{claim_id}")
            if "payer_id" in raw:
                raw = {**raw, "claim_id": raw.get("claim_id", raw.get("id")),
                       "payer": raw["payer_id"], "dos": raw.get("service_date") or raw["submitted_at"][:10]}
            return ClaimPolicyContext.model_validate(raw).model_dump(mode="json")

        raw = await load("policy_claim_context", fetch_claim) if load else await fetch_claim()
        source = ClaimPolicyContext.model_validate(raw)
        source_lines = {line.id: line for line in source.lines}
        if (source.claim_id != claim_id or len(source_lines) != len(source.lines)
                or source.payer != env.subject.get("payer_id") or source.dos.isoformat() != env.subject.get("dos")):
            raise ValueError("Policy claim context does not match the authoritative claim")
    for finding in findings:
        if finding.agent == "coverage" and not finding.policy_refs:
            raise ValueError("Coverage finding has no policy section")
        for reference in finding.policy_refs:
            policy_id, section_id = adapter.validate_python(reference).split("#", 1)
            if policy_id not in catalog:
                async def fetch(pid=policy_id):
                    if fixture_mode() and os.getenv("CLAIMFORGE_TOOL_SOURCE", "fixture") == "fixture":
                        return fixture_policy(pid)
                    raw = await api.request("GET", f"/policies/{pid}")
                    return PolicyRecord.model_validate(raw).model_dump(mode="json")
                raw = await load(f"policy:{policy_id}", fetch) if load else await fetch()
                catalog[policy_id] = PolicyRecord.model_validate(raw)
            policy = catalog[policy_id]
            section = policy.sections.get(section_id)
            line = lines.get(finding.claim_line_id, {})
            dos = date.fromisoformat(line.get("dos") or env.subject["dos"])
            payer = line.get("payer_id") or env.subject.get("payer_id")
            cpt = line.get("cpt") or env.subject.get("cpt")
            carc = str(line.get("carc", env.subject.get("carc", "")) or "")
            if source is not None:
                original = source_lines.get(finding.claim_line_id)
                if original is None or original.cpt != cpt or (original.carc or "") != carc:
                    raise ValueError("Policy claim line does not match the authoritative claim")
                payer, dos = source.payer, source.dos
            if (policy.policy_id != policy_id or policy.payer_id != payer or section is None
                    or not effective(dos, policy.effective_from, policy.effective_through)
                    or not effective(dos, section.effective_from, section.effective_through)
                    or (section.cpts and cpt not in section.cpts)
                    or (section.carcs and carc not in section.carcs)
                    or finding.kind not in section.finding_kinds):
                raise ValueError("Policy section does not support this finding for the claim line")


def fixture_policy(policy_id):
    if policy_id != "POL-GS-01":
        raise ValueError("Unknown fixture policy")
    return {"policy_id": policy_id, "payer_id": "golden-state", "effective_from": "2020-01-01", "sections": {
        "authorization": {"finding_kinds": ["improper_denial", "auth_issue"], "carcs": ["15", "197"]},
        "coverage-order": {"finding_kinds": ["eligibility_issue"]},
        "diagnosis": {"finding_kinds": ["correct_denial"], "carcs": ["50"]},
        "rates": {"finding_kinds": ["underpayment", "overpayment"]},
        "units": {"finding_kinds": ["coding_edit"]},
        "documentation": {"finding_kinds": ["missing_documentation", "lab_billing_error"]},
        "timely-filing": {"finding_kinds": ["improper_denial"], "carcs": ["29"]},
    }}
