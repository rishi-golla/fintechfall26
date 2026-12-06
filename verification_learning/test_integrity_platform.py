import hashlib
import sqlite3
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from verification_learning.integrity_platform import (
    AuditChain,
    Finding,
    LearningStore,
    Proposal,
    Validator,
    classify_root_cause,
    recovery_likelihood_priors,
    review_proposal,
    score_validator,
    split_by_group,
)


def valid_case():
    text = "Authorization supports the billed test."
    ref = "DOC-1#p1:0-20"
    policy_ref = "POL-1#rate"
    finding = Finding(
        finding_id="F-1",
        claim_line_id="LINE-1",
        kind="underpayment",
        amount_usd=Decimal("38.12"),
        evidence_refs=(ref,),
        policy_refs=(policy_ref,),
        workings={"content_hashes": {ref: hashlib.sha256(text.encode()).hexdigest()}},
    )
    proposal = Proposal(
        proposal_id="PROP-1",
        case_id="CASE-1",
        action="payment_dispute",
        claim_line_ids=("LINE-1",),
        expected_recovery_usd=Decimal("38.12"),
        finding_ids=("F-1",),
        draft={"type": "appeal_letter", "content": f"See {ref} and {policy_ref}."},
        filing_deadline=date(2027, 1, 1),
        confidence=.95,
    )
    sources = {
        "payer_id": "PAYER-1",
        "dos": "2026-09-01",
        "claim_lines": [{"claim_line_id": "LINE-1", "cpt": "80053"}],
        "recomputed_lines": {"LINE-1": {"kind": "underpayment", "amount_usd": "38.12"}},
        "documents": {"DOC-1": {"text": text}},
        "policies": {policy_ref: {
            "payer_id": "PAYER-1", "cpt": "80053",
            "effective_from": "2026-01-01", "effective_to": "2026-12-31",
        }},
    }
    return proposal, finding, sources


class IntegrityPlatformTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.temp_path = Path(self.temp.name)

    def test_critic_and_validator_verify_supported_proposal(self):
        proposal, finding, sources = valid_case()
        critique, verification = review_proposal(
            proposal, [finding], sources, as_of=date(2026, 11, 17),
            model_review=lambda _proposal, _findings: True,
        )
        self.assertEqual(critique.concerns, ())
        self.assertEqual(verification.verdict, "verified")
        self.assertTrue(all(check.ok for check in verification.checks))

    def test_missing_model_review_requires_human_review(self):
        proposal, finding, sources = valid_case()
        result = Validator().verify(
            proposal, [finding], sources, as_of=date(2026, 11, 17)
        )
        self.assertEqual(result.verdict, "needs_review")
        self.assertFalse(next(
            item for item in result.checks if item.check_id == "V-02-MODEL"
        ).ok)

    def test_validator_rejects_bad_math_and_fabricated_evidence(self):
        proposal, finding, sources = valid_case()
        bad_finding = Finding(
            **{
                **finding.__dict__,
                "amount_usd": Decimal("39.12"),
                "evidence_refs": ("DOC-FAKE#p1:0-8",),
            }
        )
        bad_proposal = Proposal(
            **{**proposal.__dict__, "expected_recovery_usd": Decimal("39.12")}
        )
        verification = Validator().verify(
            bad_proposal, [bad_finding], sources, as_of=date(2026, 11, 17)
        )
        self.assertEqual(verification.verdict, "rejected")
        self.assertTrue(any(
            not item.ok and item.check_id.startswith("V-01") for item in verification.checks
        ))
        evidence_check = next(item for item in verification.checks if item.check_id == "V-03")
        self.assertFalse(evidence_check.ok)

    def test_high_value_and_correct_denial_require_review_or_rejection(self):
        proposal, finding, sources = valid_case()
        large = Proposal(**{
            **proposal.__dict__,
            "expected_recovery_usd": Decimal("6000"),
        })
        large_finding = Finding(**{**finding.__dict__, "amount_usd": Decimal("6000")})
        sources["recomputed_lines"]["LINE-1"]["amount_usd"] = "6000"
        result = Validator().verify(large, [large_finding], sources, as_of=date(2026, 11, 17))
        self.assertEqual(result.verdict, "needs_review")

        denial = Finding("F-DENY", "LINE-1", "correct_denial")
        appeal = Proposal(
            "PROP-DENY", "CASE-1", "appeal", ("LINE-1",), Decimal("0"), ("F-DENY",),
            {"type": "appeal_letter", "content": ""},
        )
        result = Validator().verify(
            appeal, [denial], {"claim_lines": [{"claim_line_id": "LINE-1", "cpt": "80053"}]},
            as_of=date(2026, 11, 17),
        )
        self.assertEqual(result.verdict, "rejected")
        self.assertFalse(next(item for item in result.checks if item.check_id == "V-05").ok)

    def test_audit_chain_detects_tampering(self):
        chain = AuditChain(self.temp_path / "audit.sqlite3")
        first = chain.append("CASE-1", {"kind": "proposal.created", "amount": Decimal("38.12")})
        chain.append("CASE-1", {"kind": "verification.completed", "verdict": "verified"})
        self.assertEqual(first["prev_hash"], "")
        self.assertTrue(chain.verify("CASE-1")["valid"])

        db = sqlite3.connect(chain.path)
        try:
            db.execute("UPDATE audit_events SET event_json=? WHERE sequence=1", ('{"kind":"tampered"}',))
            db.commit()
        finally:
            db.close()
        result = chain.verify("CASE-1")
        self.assertFalse(result["valid"])
        self.assertEqual(result["first_bad_event"], first["event_id"])

    def test_learning_requires_confirmation_and_scopes_memory(self):
        store = LearningStore(self.temp_path / "learning.sqlite3")
        kwargs = {
            "source_event_id": "EVT-1", "agent": "audit", "scope": {"payer_id": "PAYER-1"},
            "text": "Use the date-of-service fee schedule.", "source": "validator",
            "evidence_refs": ["DOC-1#p1:0-20"],
        }
        self.assertFalse(store.record_lesson(**kwargs, confirmed=False))
        self.assertTrue(store.record_lesson(**kwargs, confirmed=True))
        self.assertFalse(store.record_lesson(**kwargs, confirmed=True))
        self.assertEqual(len(store.recall("audit", {"payer_id": "PAYER-1", "cpt": "80053"})), 1)
        self.assertEqual(store.recall("audit", {"payer_id": "PAYER-2"}), [])

    def test_instruction_gate_rollback_and_invalid_targets(self):
        store = LearningStore(self.temp_path / "learning.sqlite3")
        store.seed_instructions("audit", "Version one\n")
        patch = (
            "--- a/agents/audit/instructions.md\n"
            "+++ b/agents/audit/instructions.md\n"
            "@@ -1 +1 @@\n-Version one\n+Version two\n"
        )
        accepted = store.publish_candidate(
            agent="audit", candidate="Version two\n", patch=patch, reason="Fix rate-year errors",
            baseline={"target_errors": 4, "precision": .91, "false_appeal_rate": .02},
            candidate_metrics={"target_errors": 2, "precision": .91, "false_appeal_rate": .02},
            run_id="BENCH-1",
        )
        self.assertEqual(accepted, {"accepted": True, "version": 2, "run_id": "BENCH-1"})
        self.assertEqual(store.rollback("audit", 1, "Restore baseline"), 3)

        with self.assertRaisesRegex(ValueError, "only modify instructions.md"):
            store.publish_candidate(
                agent="audit", candidate="Unsafe",
                patch="--- a/common/policy.py\n+++ b/common/policy.py\n",
                reason="bad",
                baseline={"target_errors": 4, "precision": .91, "false_appeal_rate": .02},
                candidate_metrics={"target_errors": 2, "precision": .91, "false_appeal_rate": .02},
                run_id="BENCH-2",
            )

    def test_benchmark_helpers_keep_related_cases_together(self):
        cases = [
            {"case_id": "A1", "group_id": "A"},
            {"case_id": "A2", "group_id": "A"},
            {"case_id": "B1", "group_id": "B"},
        ]
        split = split_by_group(cases, held_out_fraction=.5)
        self.assertEqual(len(split["train"]) + len(split["held_out"]), 3)
        location = {item["case_id"]: name for name, group in split.items() for item in group}
        self.assertEqual(location["A1"], location["A2"])
        score = score_validator([
            (True, "rejected"), (True, "needs_review"), (False, "rejected"), (False, "verified")
        ])
        self.assertEqual(score.catch_rate, 1)
        self.assertEqual(score.false_rejection_rate, .5)
        self.assertEqual(
            classify_root_cause({"detail": "wrong fee schedule year"}), "wrong_rate_table"
        )
        priors = recovery_likelihood_priors([
            {"payer_id": "P1", "rule_id": "R1", "decided": True, "overturned": True},
            {"payer_id": "P1", "rule_id": "R1", "decided": True, "overturned": False},
        ])
        self.assertEqual(priors[("P1", "R1")], .5)


if __name__ == "__main__":
    unittest.main()
