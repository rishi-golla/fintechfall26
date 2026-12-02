from datetime import UTC
from decimal import Decimal
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, field_validator, model_validator


class Line(BaseModel):
    id: str
    cpt: str
    units: int = Field(default=1, gt=0)
    charge: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    contract_rate: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    patient_responsibility: Decimal = Field(default=Decimal(0), ge=0)
    paid: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    carc: str | None = None
    authorization_ref: str | None = None
    additional_diagnosis_ref: str | None = None
    distinct_specimen_ref: str | None = None

    @field_validator("cpt", "carc")
    @classmethod
    def normalize_code(cls, value):
        return value.strip().upper() if value else value


class ClaimPayload(BaseModel):
    id: str
    payer_id: str
    patient_id: str
    submitted_at: AwareDatetime
    lines: list[Line] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_lines(self):
        if len({line.id for line in self.lines}) != len(self.lines):
            raise ValueError("Line IDs must be unique within a claim")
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
