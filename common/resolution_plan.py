"""Plan line-level actions using the existing ProposedResolution contract."""
from decimal import Decimal

from common.controls import recovery_total, validate_proposal_total
from common.envelope import Contract, CorrectedClaimDraft, ProposedResolution


def choose_action(findings, deltas, *, expired, questions, abn_refs):
    kinds = {finding.kind for finding in findings}
    if expired:
        return "accept_denial"
    if questions or "missing_documentation" in kinds:
        return "request_more_info"
    if "overpayment" in kinds or any("discrepancies" in item.workings for item in findings):
        return "escalate"
    if deltas:
        if any(item.kind == "lab_billing_error" and item.agent == "audit" for item in findings):
            return "escalate"
        return "corrected_claim"
    if any(item.kind == "improper_denial" and item.evidence_refs for item in findings):
        return "appeal"
    if "underpayment" in kinds and "correct_denial" not in kinds:
        return "payment_dispute"
    if any(item.kind == "eligibility_issue" and isinstance(item.actual, dict)
           and item.actual.get("payer_order") in {"secondary", "other_primary"} for item in findings):
        return "bill_secondary"
    if "correct_denial" in kinds and abn_refs:
        return "bill_patient"
    if kinds & {"correct_denial", "auth_issue", "lab_billing_error", "coding_edit", "eligibility_issue"}:
        return "accept_denial"
    return "escalate"


class ResolutionPlan(Contract):
    proposals: list[ProposedResolution]
    expected_recovery_usd: Decimal

    def validate_findings(self, case_id, findings, *, attempt=None):
        known = {item.finding_id: item for item in findings}
        scoped = set()
        ids = set()
        assigned = set()
        for proposal in self.proposals:
            lines = set(proposal.claim_line_ids)
            if (not lines or len(lines) != len(proposal.claim_line_ids) or scoped & lines
                    or proposal.case_id != case_id or proposal.proposal_id in ids
                    or (attempt is not None and proposal.attempt != attempt)):
                raise ValueError("Resolution plan has overlapping or invalid proposal scope")
            if not set(proposal.finding_ids) <= known.keys():
                raise ValueError("Resolution plan references an unknown finding")
            scoped.update(lines)
            ids.add(proposal.proposal_id)
            assigned.update(proposal.finding_ids)
            validate_proposal_total(proposal, [known[key] for key in proposal.finding_ids])
        if assigned != known.keys():
            raise ValueError("Resolution plan omitted a finding")
        if self.expected_recovery_usd != sum((item.expected_recovery_usd for item in self.proposals), Decimal(0)):
            raise ValueError("Resolution plan total does not match its proposals")


def build_proposal(env, *, proposal_id, action, line_ids, findings, deltas, deadline, questions, attempt):
    refs = sorted({ref for item in findings for ref in item.evidence_refs + item.policy_refs})
    draft = None
    if action == "corrected_claim":
        draft = CorrectedClaimDraft(delta=list(deltas))
    if action in {"appeal", "payment_dispute"}:
        relevant = [item for item in findings if item.kind in {"improper_denial", "underpayment"}]
        arguments = "\n".join(f"{item.claim_line_id}: {item.rationale}" for item in relevant)
        enclosures = sorted({ref.split("#")[0] for item in relevant for ref in item.evidence_refs})
        subject = env.subject
        line_codes = {line["id"]: line.get("carc") for line in subject.get("lines", [])}
        reasons = ", ".join(f"{line}: {line_codes.get(line, subject.get('carc')) or 'payment variance'}"
                            for line in line_ids)
        draft = {"type": "appeal_letter", "content": (
            f"To {subject.get('payer_id', 'payer')}\nRe: {env.claim_id} / {', '.join(line_ids)}\n"
            f"Denial reason: {reasons}\n\nPlease reconsider the adjudication.\n{arguments}\n\n"
            f"Citations: {', '.join(refs)}\nEnclosures: {', '.join(enclosures)}")}
    return ProposedResolution(
        proposal_id=proposal_id, case_id=env.case_id, action=action, claim_line_ids=line_ids,
        expected_recovery_usd=recovery_total(action, findings, deltas),
        finding_ids=[item.finding_id for item in findings], draft=draft, filing_deadline=deadline,
        open_questions=questions, confidence=.5 if questions else .95, attempt=attempt,
    )
