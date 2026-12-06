from datetime import UTC, date
from decimal import Decimal
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, field_validator, model_validator


class Line(BaseModel):
    id: str
    cpt: str
    units: int = Field(default=1, gt=0)
    charge: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    contract_rate: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    patient_responsibility: Decimal = Field(default=Decimal(0), ge=0, max_digits=14, decimal_places=2)
    paid: Decimal | None = Field(ge=0, max_digits=14, decimal_places=2)
    carc: str | None = None
    authorization_ref: str | None = None
    additional_diagnosis_ref: str | None = None
    distinct_specimen_ref: str | None = None
    repeat_test_ref: str | None = None
    submission_receipt_ref: str | None = None
    secondary_coverage_ref: str | None = None
    contract_ref: str | None = None
    diagnosis_covered: bool = True
    authorization_required: bool = False
    duplicate: bool = False
    mue_limit: int = Field(default=10, ge=1)

    @field_validator("cpt", "carc")
    @classmethod
    def normalize_code(cls, value):
        return value.strip().upper() if value else value


class SourceDocument(BaseModel):
    doc_id: str
    kind: str
    text: str = Field(min_length=1)


class ClaimPayload(BaseModel):
    id: str
    payer_id: str
    patient_id: str
    submitted_at: AwareDatetime
    lines: list[Line] = Field(min_length=1)
    case_id: str | None = None
    service_date: date | None = None
    as_of: date | None = None
    filing_deadline: date | None = None
    eligible: bool = True
    payer_order: Literal["primary", "secondary", "other_primary", "none"] = "primary"
    documents: list[SourceDocument] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_lines(self):
        if len({line.id for line in self.lines}) != len(self.lines):
            raise ValueError("Line IDs must be unique within a claim")
        if len({doc.doc_id for doc in self.documents}) != len(self.documents):
            raise ValueError("Document IDs must be unique within a claim")
        return self

    @field_validator("submitted_at")
    @classmethod
    def utc(cls, value):
        return value.astimezone(UTC)


class IntakeEnvelope(BaseModel):
    event_id: str = Field(pattern=r"^EVT-")
    type: Literal["claim.submitted"]
    ts: AwareDatetime
    sim_ts: AwareDatetime
    claim_id: str
    payload: ClaimPayload
    source: Literal["sim", "demo"] = "sim"
    history: bool = False

    @model_validator(mode="after")
    def matching_id(self):
        if self.claim_id != self.payload.id:
            raise ValueError("Envelope and payload claim IDs differ")
        return self
