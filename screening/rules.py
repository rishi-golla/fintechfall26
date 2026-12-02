"""Fixture screening, not final adjudication. Amounts use Decimal throughout."""

from decimal import Decimal

from app.schemas.claims import ClaimPayload

VERSION = "screen-v1"
DENIAL_CODES = {"15", "16", "18", "27", "29", "31", "50", "97", "197"}


def screen(claim: ClaimPayload):
    findings = []
    partial = any(x.paid > 0 for x in claim.lines)
    for line in claim.lines:
        expected = max(Decimal(0), line.contract_rate * line.units - line.patient_responsibility)
        variance = max(Decimal(0), expected - line.paid)
        denied = line.paid == 0 and line.carc in DENIAL_CODES
        refs = [f"LINE:{line.id}"]
        rules = []
        if denied:
            rules.append("R-01")
        if line.paid > 0 and variance > max(expected * Decimal("0.02"), Decimal(5)):
            rules.append("R-02")
        if denied and partial:
            rules.append("R-03")
        if denied and line.carc == "97" and line.distinct_specimen_ref:
            rules.append("R-04")
            refs.append(line.distinct_specimen_ref)
        if denied and line.carc in {"197", "15"} and line.authorization_ref:
            rules.append("R-05")
            refs.append(line.authorization_ref)
        if denied and line.carc == "50" and line.additional_diagnosis_ref:
            rules.append("R-06")
            refs.append(line.additional_diagnosis_ref)
        for rule in rules:
            findings.append(
                {
                    "rule": rule,
                    "line_id": line.id,
                    "dollars_at_risk": str(variance),
                    "evidence_refs": refs,
                }
            )
    return findings


def total_risk(findings):
    # Multiple rules on one line must not count the same dollars twice.
    amounts = {}
    for finding in findings:
        amounts[finding["line_id"]] = Decimal(finding["dollars_at_risk"])
    return sum(amounts.values(), Decimal(0))
