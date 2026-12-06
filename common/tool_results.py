"""Responses consumed by the investigation tools, with additive server fields tolerated."""
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictBool, StrictInt, StringConstraints

from common.envelope import ClaimDelta

EvidenceRef = Annotated[str, StringConstraints(pattern=r"^(?:DOC|CON|POL)-[\w-]+#p[1-9]\d*:\d+-\d+$")]
PolicyRef = Annotated[str, StringConstraints(pattern=r"^POL-[\w-]+#[\w.-]+$")]
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Money = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
Amount = Annotated[Decimal, Field(allow_inf_nan=False)]


class Sources(BaseModel):
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    policy_refs: list[PolicyRef] = Field(default_factory=list)
    # Observed hashes of cited records; the independent verifier compares them with stored text.
    content_hashes: dict[EvidenceRef, Digest] = Field(default_factory=dict)


class Eligibility(Sources):
    active: StrictBool


class Authorization(Sources):
    on_file: StrictBool
    valid_on_dos: StrictBool
    denied_amount_usd: Money


class Policy(Sources):
    authorization_required: StrictBool


class Diagnosis(Sources):
    covered: StrictBool


class Rate(Sources):
    rate: Money | None


class Workings(BaseModel):
    rate: Money
    units: Annotated[int, Field(gt=0)]
    patient_responsibility: Money
    expected: Money
    paid: Money
    variance: Amount
    tolerance: Money
    dos: date | None = None
    # Hashes of the contract records the rate came from, observed by the tool.
    content_hashes: dict[EvidenceRef, Digest] = Field(default_factory=dict)


class CoverageOrder(Sources):
    payer_order: Literal["primary", "secondary", "other_primary", "none"]
    payer_id: str | None = None
    secondary_recovery: dict[str, Workings] | None = None


class Reimbursement(Sources):
    kind: Literal["underpayment", "overpayment"] | None
    amount_usd: Money
    # Absent while the payer has not returned a remittance for the line.
    workings: Workings | None = None


class Duplicate(Sources):
    duplicate: StrictBool


class PTP(Sources):
    incorrect_bundling: StrictBool


class MUE(Sources):
    exceeded: StrictBool


class ClaimRemitLine(BaseModel):
    id: str
    paid: StrictInt | None
    patient: StrictInt
    allowed_cents: StrictInt | None = None


class ClaimRemitSnapshot(BaseModel):
    claim_id: str
    lines: list[ClaimRemitLine]


class RemitLine(BaseModel):
    claim_line_id: str
    paid_cents: StrictInt
    patient_responsibility_cents: StrictInt
    allowed_cents: StrictInt | None = None


class RemitSnapshot(BaseModel):
    claim_id: str
    lines: list[RemitLine]


class RemitDiscrepancy(Sources):
    claim_line_id: str
    expected: Money | None
    actual: Money | None
    kind: Literal["allowed", "payment", "patient_responsibility", "missing_remit", "unexpected_remit"]


class Reconciliation(BaseModel):
    claim_id: str
    carc: str | None = None
    discrepancies: list[RemitDiscrepancy] = Field(default_factory=list)


class DocumentSummary(BaseModel):
    doc_id: Annotated[str, StringConstraints(pattern=r"^(?:DOC|CON|POL)-[\w-]+$")]
    kind: str
    claim_id: str | None = None


class Page(BaseModel):
    page: Annotated[int, Field(gt=0)]
    start: Annotated[int, Field(ge=0)]
    end: Annotated[int, Field(gt=0)]


class Document(DocumentSummary):
    text: str
    content_hash: Digest
    citation_query: str | None = None
    page_map: list[Page] = Field(default_factory=list)


class DocumentList(BaseModel):
    documents: list[DocumentSummary]


class Span(BaseModel):
    ref: EvidenceRef
    content_hash: Digest


class Receipt(BaseModel):
    submitted: date
    deadline: date
    evidence_ref: EvidenceRef


class Packet(Sources):
    missing: list[str]
    inconsistent: list[str]
    supported_deltas: list[ClaimDelta] = Field(default_factory=list)
    timely_submission: Receipt | None = None
    abn_ref: EvidenceRef | None = None


class ReviewSources(BaseModel):
    """Stored records the Validator recomputes from (documents, policies, contract math)."""
    sources: dict


class DocumentationRequest(BaseModel):
    request_id: str = Field(min_length=1)


RESULTS = {
    "get_eligibility": Eligibility, "get_coverage_order": CoverageOrder,
    "get_authorizations": Authorization, "get_payer_policy": Policy,
    "search_policy_text": Sources, "check_dx_coverage": Diagnosis,
    "get_contract_rate": Rate, "recompute_line": Reimbursement, "find_duplicates": Duplicate,
    "check_ncci_ptp": PTP, "check_mue": MUE, "reconcile_remit": Reconciliation,
    "list_documents": DocumentList, "get_document": Document, "find_span": Span,
    "check_packet": Packet, "get_review_sources": ReviewSources, "request_documentation": DocumentationRequest,
}

