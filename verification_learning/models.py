from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Claim:
    payer: str
    service_year: int
    paid: Decimal


@dataclass(frozen=True)
class Proposal:
    recovery: Decimal
    rate_year: int
    evidence_id: str


# These are fictional records. The Validator reads them independently of the proposal.
CLAIM = Claim("Bayview Demo Payer", 2026, Decimal("61.88"))
RATES = {2025: Decimal("110.00"), 2026: Decimal("100.00")}
RATE_DOCUMENTS = {"DOC-2025": 2025, "DOC-2026": 2026}
