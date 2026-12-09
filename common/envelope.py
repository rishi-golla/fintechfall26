from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Priority = Literal["P0", "P1", "P2", "P3"]
FindingKind = Literal["improper_denial", "underpayment", "overpayment", "lab_billing_error",
                      "correct_denial", "missing_documentation", "coding_edit",
                      "eligibility_issue", "auth_issue"]
Outcome = Literal["covered", "not_covered", "auth_required", "auth_on_file", "underpaid",
                  "overpaid", "paid_correctly", "duplicate", "coding_edit", "documented",
                  "missing_documentation", "proposed", "verified", "rejected", "needs_review",
                  "concerns_found", "no_concerns", "lesson_recorded", "not_implemented"]
Action = Literal["appeal", "corrected_claim", "payment_dispute", "accept_denial",
                 "bill_secondary", "bill_patient", "escalate", "request_more_info"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TaskEnvelope(Contract):
    task_type: str
    case_id: str
    claim_id: str
    display_id: str
    subject: dict = Field(default_factory=dict)
    evidence_refs: list[str] = Field(default_factory=list)
    requested_output: str = ""
    priority: Priority = "P2"
    deadline_s: float = Field(default=120, gt=0, le=3600)


class DelegationMeta(Contract):
    case_id: str
    from_agent: str
    parent_task_id: str | None = None
    correlation_id: str
    causation_id: str | None = None
    delegation_depth: int = Field(default=0, ge=0)
    visited: list[str] = Field(default_factory=list)
    idempotency_key: str = Field(min_length=1, max_length=512)
    priority: Priority = "P2"


class Finding(Contract):
    finding_id: str
    case_id: str
    claim_line_id: str
    agent: str
    kind: FindingKind
    amount_usd: Decimal = Field(default=Decimal(0), ge=0)
    expected: dict | str | None = None
    actual: dict | str | None = None
    workings: dict = Field(default_factory=dict)
    evidence_refs: list[str] = Field(default_factory=list)
    policy_refs: list[str] = Field(default_factory=list)
    confidence: float = Field(default=1, ge=0, le=1)
    rationale: str
    instr_version: str
    memory_ids: list[str] = Field(default_factory=list)


class ClaimDelta(Contract):
    claim_line_id: str
    field: Literal["authorization_number", "icd10", "modifier", "cpt", "units"]
    value: str | int
    evidence_ref: str
    support: Literal["authorization", "requisition", "distinct_specimen", "repeat_test", "source_record"]


class AppealDraft(Contract):
    type: Literal["appeal_letter"] = "appeal_letter"
    content: str


class CorrectedClaimDraft(Contract):
    type: Literal["corrected_claim"] = "corrected_claim"
    delta: list[ClaimDelta]


class ProposedResolution(Contract):
    proposal_id: str
    case_id: str
    action: Action
    claim_line_ids: list[str]
    expected_recovery_usd: Decimal = Field(ge=0)
    finding_ids: list[str]
    draft: AppealDraft | CorrectedClaimDraft | None = None
    filing_deadline: date | None = None
    open_questions: list[str]
    confidence: float = Field(ge=0, le=1)
    attempt: int = Field(ge=1, le=3)


class TaskError(Contract):
    code: str
    detail: str
    skill: str | None = None
    task_id: str | None = None


class ResultArtifact(Contract):
    outcome: Outcome
    confidence: float = Field(default=1, ge=0, le=1)
    findings: list[Finding] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    evidence_hashes: dict[str, str] = Field(default_factory=dict)
    policy_ids: list[str] = Field(default_factory=list)
    model_used: str
    instr_version: str
    memory_ids: list[str] = Field(default_factory=list)
    recommended_next: list[str] = Field(default_factory=list)
    errors: list[TaskError] = Field(default_factory=list)
    proposal: ProposedResolution | None = None
    supported_deltas: list[ClaimDelta] = Field(default_factory=list)
    reimbursement_workings: dict[str, dict] = Field(default_factory=dict)
    abn_refs: list[str] = Field(default_factory=list)
    evidence_by_kind: dict[str, list[str]] = Field(default_factory=dict)
    # Verification agents: the Critic's typed concerns and the Validator's checks and verdict.
    critique: dict | None = None
    verification: dict | None = None
    concern_checks: list[dict] = Field(default_factory=list)
    lesson: dict | None = None


class VerificationCheck(Contract):
    check_id: str
    name: str
    ok: bool
    expected: object
    actual: object
    severity: Literal["hard", "soft"]


class ConcernCheck(Contract):
    concern_id: str
    upheld: bool
    reason: str


class VerificationResult(Contract):
    verification_id: str
    proposal_id: str
    verdict: Literal["verified", "rejected", "needs_review"]
    checks: list[VerificationCheck]
    concerns_checked: list[ConcernCheck]
    notes: str


class Concern(Contract):
    concern_id: str
    type: Literal["hallucination", "unsupported_assumption", "overlooked_policy",
                  "contradictory_evidence", "calculation_error", "compliance_risk", "deadline_risk"]
    severity: Literal["low", "medium", "high"]
    claim: str
    counter_evidence_refs: list[str]
    requested_investigation: str


class Critique(Contract):
    critique_id: str
    proposal_id: str
    concerns: list[Concern]


class MemoryScope(Contract):
    payer_id: str | None = None
    cpt: str | None = None
    carc: str | None = None
    skill: str | None = None


class Lesson(Contract):
    lesson_id: str
    agent: str
    type: Literal["memory", "instruction"]
    scope: MemoryScope
    text_or_diff: str
    confidence: float = Field(ge=0, le=1)
    source: Literal["validator", "human", "payer_outcome"]
    evidence_refs: list[str]
    benchmark_run_id: str | None = None


class Friction(Contract):
    kind: Literal["retry", "reject", "policy_deny", "timeout", "missing_doc",
                  "redelegation", "human_override", "flag"]
    detail: str
    cost_s: float = Field(ge=0)
