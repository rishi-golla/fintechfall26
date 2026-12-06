from .models import Claim, Proposal


def challenge_proposal(claim: Claim, proposal: Proposal) -> list[str]:
    """The Critic identifies a possible problem for the Validator to check."""
    if proposal.rate_year != claim.service_year:
        return ["The fee schedule year differs from the date of service."]
    return []
