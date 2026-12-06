"""Map stored canonical claims to the team's A2A envelope without changing money units."""

from app.schemas.claims import ClaimPayload
from common.envelope import TaskEnvelope
from screening.rules import DENIAL_CODES


def envelope(claim_row, case, findings):
    claim = ClaimPayload.model_validate(claim_row.payload)
    auth = next((x for x in claim.lines if x.carc in {"197", "15"}), claim.lines[0])
    return TaskEnvelope(
        task_type="investigate_case",
        case_id=case.id,
        claim_id=claim.id,
        display_id=case.id,
        priority=f"P{case.priority}",
        subject={
            "payer_id": claim.payer_id,
            "member_id": claim.patient_id,
            "dos": str(claim.service_date or claim.submitted_at.date()),
            "as_of": str(claim.as_of or claim.submitted_at.date()),
            "filing_deadline": str(claim.filing_deadline) if claim.filing_deadline else None,
            "claim_line_ids": [x.id for x in claim.lines],
            "cpt": auth.cpt,
            "carc": auth.carc or "",
            "screen_reasons": ([{"kind": x["rule"], "claim_line_id": x.get("line_id", x.get("claim_line_id"))} for x in findings]
                               + [{"kind": str(x.carc), "claim_line_id": x.id} for x in claim.lines if x.carc]),
            "required_kinds": ["authorization"] if any(x.authorization_ref for x in claim.lines) else [],
            # Missing-document workflows are not automatically fabricated by the integration.
            "request_missing": False,
            "lines": [
                {
                    "id": x.id,
                    "cpt": x.cpt,
                    "units": x.units,
                    "carc": x.carc or "",
                    "rate": str(x.contract_rate),
                    "patient": str(x.patient_responsibility),
                    "paid": str(x.paid) if x.paid is not None else None,
                    "denied": x.paid == 0 and x.carc in DENIAL_CODES,
                }
                for x in claim.lines
            ],
        },
    )
