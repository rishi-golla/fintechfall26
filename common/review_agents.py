"""Validator and Critic as A2A agents.

The Critic raises typed concerns and hands them to the Validator (verify_concerns); the Validator
recomputes everything from stored records and issues the one final verdict (verify_proposal).
Neither can edit findings or proposals, and neither receives patient names or addresses.
"""
import json
from dataclasses import asdict
from datetime import date
from decimal import Decimal

from common.envelope import TaskError
from common.model_review import configured, review_reasoning
from common.runtime import ClaimAgent
from verification_learning.integrity_platform import (
    Concern,
    Critic,
    Finding,
    Proposal,
    Validator,
    canonical_json,
)


def plain(value):
    """JSON-safe copy (Decimals as strings, tuples as lists) for the result artifact."""
    return json.loads(canonical_json(value))


def parse_findings(items):
    fields = Finding.__dataclass_fields__
    return [Finding(**{**{k: v for k, v in item.items() if k in fields},
                       "amount_usd": Decimal(str(item.get("amount_usd", "0")))}) for item in items]


def parse_proposal(raw):
    values = {k: v for k, v in raw.items() if k in Proposal.__dataclass_fields__}
    values["expected_recovery_usd"] = Decimal(str(values["expected_recovery_usd"]))
    values["filing_deadline"] = date.fromisoformat(values["filing_deadline"]) if values.get("filing_deadline") else None
    return Proposal(**values)


def parse_concerns(items):
    return [Concern(concern_id=c["concern_id"], type=c["type"], severity=c["severity"], claim=c["claim"],
                    counter_evidence_refs=tuple(c.get("counter_evidence_refs", ())),
                    requested_investigation=c.get("requested_investigation")) for c in items]


class ValidatorAgent(ClaimAgent):
    async def handle(self, env, meta, task_id, updater):
        run, subject = updater, env.subject
        proposal = parse_proposal(subject["proposal"])
        findings = parse_findings(subject["findings"])
        concerns = parse_concerns(subject.get("concerns", []))
        # Sources come from stored records through the API, never from the investigators' own report.
        fetched = await run.tool("get_review_sources", claim_id=env.claim_id)
        sources = fetched["sources"]
        sources["evidence_hashes"] = {**sources.get("evidence_hashes", {}), **subject.get("evidence_hashes", {})}
        # Second opinion on the reasoning, once per final verdict; the journal replays it on retries.
        review = None
        if env.task_type == "verify_proposal":
            # The reviewer is told which facts code has already established, so it judges only the reasoning.
            as_of = date.fromisoformat(subject["as_of"])
            checked = [check for check in Validator().verify(proposal, findings, sources, as_of=as_of).checks
                       if check.severity == "hard"]
            # Only the findings behind this proposal: other lines have their own proposal and review.
            own = [finding for finding in findings if finding.finding_id in proposal.finding_ids]
            review = await run.step("model-review:v3", lambda: review_reasoning(self.http, proposal, own, sources, checked))
        verification = Validator().verify(proposal, findings, sources, as_of=date.fromisoformat(subject["as_of"]),
                                          concerns=concerns,
                                          model_review=(lambda *_: review["supported"]) if review else None)
        data = plain(asdict(verification))
        data["model_review"] = review
        # A configured reviewer that gave no answer is a fault to retry, not an objection.
        data["model_review_unanswered"] = env.task_type == "verify_proposal" and configured() and review is None
        if env.task_type == "verify_concerns":
            upheld = [c for c in data["concerns_checked"] if c["upheld"]]
            outcome = "concerns_found" if upheld or data["unresolved_concerns"] else "no_concerns"
            return run.result(outcome, concern_checks=data["concerns_checked"], verification=data)
        return run.result(data["verdict"], verification=data, concern_checks=data["concerns_checked"])


class CriticAgent(ClaimAgent):
    async def handle(self, env, meta, task_id, updater):
        run, subject = updater, env.subject
        proposal = parse_proposal(subject["proposal"])
        findings = parse_findings(subject["findings"])
        critique = Critic().review(proposal, findings, date.fromisoformat(subject["as_of"]))
        data = plain(asdict(critique))
        checks, errors = [], []
        if critique.concerns:
            # The Critic never decides; the Validator independently tests each concern.
            child = await run.delegate("verify_concerns", env.model_copy(update={"subject": {
                **subject, "concerns": data["concerns"]}}))
            if isinstance(child, TaskError):
                errors.append(child)
            else:
                checks = child.concern_checks
        return run.result("concerns_found" if critique.concerns else "no_concerns", critique=data,
                          concern_checks=checks, errors=errors, recommended_next=list(data["recommended_next"]))
