from .models import Claim


def learn_from_review(claim: Claim, failures: list[str]) -> str | None:
    """Create a scoped lesson from an independently confirmed mistake."""
    if "Wrong fee schedule year" in failures:
        return f"{claim.payer}: select the fee schedule using the date of service."
    return None
