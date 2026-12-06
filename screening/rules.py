"""Canonical dollar payload -> shared PRD rule engine (integer cents)."""

from decimal import Decimal

from app.claims.screen import screen as screen_cents
from app.schemas.claims import ClaimPayload

VERSION = "screen-v2"
DENIAL_CODES = {"15", "16", "18", "22", "27", "29", "31", "50", "97", "151", "197"}
REF_FIELDS = {
    "authorization": "authorization_ref",
    "covered_diagnosis_on_order": "additional_diagnosis_ref",
    "distinct_specimen": "distinct_specimen_ref",
    "repeat_collection": "repeat_test_ref",
    "timely_receipt": "submission_receipt_ref",
    "secondary_coverage": "secondary_coverage_ref",
    "contract": "contract_ref",
}


def cents(amount):
    if amount is None:
        return None
    exact = Decimal(amount) * 100
    if exact != exact.to_integral_value():
        raise ValueError("Money must have at most two decimal places")
    return int(exact)


def legacy_snapshot(claim: ClaimPayload):
    as_of = claim.as_of or claim.submitted_at.date()
    # Old fixtures had no deadlines. Keep them neutral rather than inventing urgency.
    from datetime import timedelta

    return {
        "claim_id": claim.id,
        "member": claim.patient_id,
        "payer": claim.payer_id,
        "dos": str(claim.service_date or claim.submitted_at.date()),
        "submitted": str(claim.submitted_at.date()),
        "deadline": str(claim.filing_deadline or as_of + timedelta(days=365)),
        "lines": [
            {
                "id": line.id,
                "cpt": line.cpt,
                "units": line.units,
                "rate": cents(line.contract_rate),
                "patient": cents(line.patient_responsibility),
                "paid": cents(line.paid),
                "carc": line.carc or "",
                "evidence": {
                    kind: getattr(line, field) for kind, field in REF_FIELDS.items() if getattr(line, field)
                },
            }
            for line in claim.lines
        ],
    }


def evaluate(claim: ClaimPayload):
    raw = screen_cents(legacy_snapshot(claim), claim.as_of or claim.submitted_at.date())
    findings = [
        {
            "rule": r["rule"],
            "line_id": r["line_id"],
            "dollars_at_risk": str(Decimal(r["cents"]) / 100),
            "evidence_refs": r["evidence_refs"],
        }
        for r in raw["reasons"]
    ]
    return findings, int(raw["priority"][1:]), raw["score"]


def screen(claim):
    return evaluate(claim)[0]


def total_risk(findings):
    return sum({f["line_id"]: Decimal(f["dollars_at_risk"]) for f in findings}.values(), Decimal(0))
