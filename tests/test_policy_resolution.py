import asyncio

import httpx
import pytest

from common.envelope import Finding
from common.fixtures import hero
from common.policy_refs import validate_policy_references
from common.resolution_plan import ResolutionPlan
from common.tools import ClaimsAPI


@pytest.mark.parametrize("change", [
    {},
    {"policy_id": "POL-imposter"},
    {"payer_id": "other-payer"},
    {"effective_from": "2025-01-01", "effective_through": "2025-12-31"},
    {"effective_from": "2027-01-01"},
    {"sections": {"other": {"finding_kinds": ["improper_denial"]}}},
    {"sections": {"authorization": {"finding_kinds": ["improper_denial"], "cpts": ["12345"]}}},
    {"sections": {"authorization": {"finding_kinds": ["improper_denial"], "carcs": ["18"]}}},
    {"sections": {"authorization": {"finding_kinds": ["auth_issue"]}}},
    {"sections": {"authorization": {"finding_kinds": ["improper_denial"], "effective_through": "2025-12-31"}}},
])
def test_policy_section_resolves_against_authoritative_record(monkeypatch, change):
    monkeypatch.setenv("CLAIMFORGE_MODE", "live")
    env = hero()
    finding = Finding(finding_id="f1", case_id=env.case_id, claim_line_id="LINE-42-A", agent="coverage",
                      kind="improper_denial", policy_refs=["POL-GS-01#authorization"],
                      rationale="Authorization was in force.", instr_version="2")
    policy = {"policy_id": "POL-GS-01", "payer_id": "golden-state", "effective_from": "2026-01-01",
              "sections": {"authorization": {"finding_kinds": ["improper_denial"],
                                            "cpts": ["81479"], "carcs": ["197"]}}}

    async def transport(request):
        assert request.method == "GET"
        if request.url.path == "/claims/CLM-10423":
            return httpx.Response(200, json={"claim_id": env.claim_id, "payer": "golden-state",
                                             "dos": "2026-09-01", "lines": env.subject["lines"]})
        assert request.url.path == "/policies/POL-GS-01"
        return httpx.Response(200, json={**policy, **change})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            await validate_policy_references(ClaimsAPI("coverage", client), env, [finding])

    if change:
        with pytest.raises(ValueError, match="does not support"):
            asyncio.run(run())
    else:
        asyncio.run(run())


def test_resolution_plan_rejects_overlapping_proposals():
    proposal = {"proposal_id": "p1", "case_id": "CASE-0042", "action": "accept_denial",
                "claim_line_ids": ["line"], "expected_recovery_usd": "0", "finding_ids": [],
                "open_questions": [], "confidence": 1, "attempt": 1}
    plan = ResolutionPlan.model_validate({"proposals": [proposal, {**proposal, "proposal_id": "p2"}],
                                          "expected_recovery_usd": "0"})
    with pytest.raises(ValueError, match="overlapping"):
        plan.validate_findings("CASE-0042", [], attempt=1)


def test_policy_claim_identity_must_match_the_source(monkeypatch):
    monkeypatch.setenv("CLAIMFORGE_MODE", "live")
    env = hero()
    finding = Finding(finding_id="f1", case_id=env.case_id, claim_line_id="LINE-42-A", agent="coverage",
                      kind="improper_denial", policy_refs=["POL-GS-01#authorization"],
                      rationale="Authorization was in force.", instr_version="2")

    async def transport(request):
        assert request.url.path == "/claims/CLM-10423"
        return httpx.Response(200, json={"claim_id": "CLM-different", "payer": "golden-state",
                                         "dos": "2026-09-01", "lines": env.subject["lines"]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
            await validate_policy_references(ClaimsAPI("coverage", client), env, [finding])

    with pytest.raises(ValueError, match="does not match the authoritative claim"):
        asyncio.run(run())
