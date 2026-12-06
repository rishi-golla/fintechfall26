"""Run the isolated ClaimForge verification and learning demonstration."""
import hashlib
import sqlite3
import tempfile
from datetime import date
from decimal import Decimal
from pathlib import Path

from verification_learning.critic import challenge_proposal
from verification_learning.integrity_platform import (
    AuditChain,
    Finding,
    LearningStore,
    Proposal,
    review_proposal,
)
from verification_learning.learning import learn_from_review
from verification_learning.models import CLAIM
from verification_learning.models import Proposal as DemoProposal
from verification_learning.validator import verify_proposal


def main():
    flawed = DemoProposal(
        recovery=Decimal("48.12"), rate_year=2025, evidence_id="DOC-2025"
    )
    concerns = challenge_proposal(CLAIM, flawed)
    verdict, failures = verify_proposal(CLAIM, flawed)
    lesson = learn_from_review(CLAIM, failures)

    text = "Payment variance computed from the 2025 fee schedule."
    evidence_ref = "DOC-DEMO#p1:0-20"
    policy_ref = "POL-DEMO#rate"
    finding = Finding(
        finding_id="F-DEMO",
        claim_line_id="LINE-DEMO",
        kind="underpayment",
        amount_usd=Decimal("48.12"),
        evidence_refs=(evidence_ref,),
        policy_refs=(policy_ref,),
        workings={
            "rate_year": 2025,
            "dos": "2026-09-01",
            "content_hashes": {
                evidence_ref: hashlib.sha256(text.encode("utf-8")).hexdigest()
            },
        },
    )
    proposal = Proposal(
        proposal_id="PROP-DEMO",
        case_id="CASE-DEMO",
        action="payment_dispute",
        claim_line_ids=("LINE-DEMO",),
        expected_recovery_usd=Decimal("48.12"),
        finding_ids=("F-DEMO",),
        draft={
            "type": "appeal_letter",
            "content": f"Please review {evidence_ref} under {policy_ref}.",
        },
        filing_deadline=date(2027, 1, 1),
    )
    sources = {
        "payer_id": "DEMO-PAYER",
        "dos": "2026-09-01",
        "claim_lines": [{"claim_line_id": "LINE-DEMO", "cpt": "80053"}],
        "recomputed_lines": {
            "LINE-DEMO": {"kind": "underpayment", "amount_usd": "38.12"}
        },
        "documents": {"DOC-DEMO": {"text": text}},
        "policies": {
            policy_ref: {
                "payer_id": "DEMO-PAYER",
                "cpt": "80053",
                "effective_from": "2026-01-01",
                "effective_to": "2026-12-31",
            }
        },
    }

    with tempfile.TemporaryDirectory(prefix="claimforge-verification-learning-") as directory:
        root = Path(directory)
        store = LearningStore(root / "learning.sqlite3")
        store.record_lesson(
            source_event_id="EVT-DEMO",
            agent="audit",
            scope={"payer_id": CLAIM.payer},
            text=lesson or "Use the fee schedule effective on the date of service.",
            source="validator",
            confirmed=verdict == "Rejected",
        )
        critique, verification = review_proposal(
            proposal, [finding], sources, as_of=date(2026, 11, 17)
        )

        chain = AuditChain(root / "audit.sqlite3")
        recorded = chain.append("CASE-DEMO", {
            "kind": "verification.completed",
            "proposal_id": proposal.proposal_id,
            "verdict": verification.verdict,
            "concern_count": len(critique.concerns),
        })
        intact = chain.verify("CASE-DEMO")["valid"]
        db = sqlite3.connect(chain.path)
        try:
            db.execute(
                "UPDATE audit_events SET event_json=? WHERE event_id=?",
                ('{"kind":"tampered"}', recorded["event_id"]),
            )
            db.commit()
        finally:
            db.close()
        tamper_detected = not chain.verify("CASE-DEMO")["valid"]

    print(f"Critic concerns: {len(concerns)}")
    print(f"Validator verdict: {verdict} ({'; '.join(failures)})")
    print(f"Scoped learning lesson: {lesson}")
    print(f"Independent platform review: {verification.verdict}")
    print(f"Audit chain intact before tampering: {intact}")
    print(f"Audit tampering detected: {tamper_detected}")


if __name__ == "__main__":
    main()
