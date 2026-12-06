from .models import RATE_DOCUMENTS, RATES, Claim, Proposal


def verify_proposal(claim: Claim, proposal: Proposal) -> tuple[str, list[str]]:
    """The Validator checks the source rate, calculation, and citation."""
    expected = RATES[claim.service_year] - claim.paid
    failures = []
    if proposal.rate_year != claim.service_year:
        failures.append("Wrong fee schedule year")
    if proposal.recovery != expected:
        failures.append(f"Expected ${expected:.2f}, received ${proposal.recovery:.2f}")
    if RATE_DOCUMENTS.get(proposal.evidence_id) != claim.service_year:
        failures.append("Citation does not identify the applicable fee schedule")
    return ("Rejected", failures) if failures else ("Verified", [])
