"""The generated world must contain every PRD scenario with records the controls can cite."""
import re

from app.demo_evaluation import matched_amount
from sim.extended import generate_extended


def test_every_scenario_is_planted_with_line_level_labels_and_citable_records():
    events = list(generate_extended(60, 42))
    codes = {label["scenario_code"] for event in events for label in event["answer_key"]}
    assert {"S-01", "S-02", "S-03", "S-04", "S-05", "S-06", "S-07", "S-08",
            "D-01", "D-02", "D-03", "D-04", "D-05"} <= codes
    for event in events:
        payload = event["payload"]
        lines = {line["id"] for line in payload["lines"]}
        assert {label["claim_line_id"] for label in event["answer_key"]} == lines
        assert "answer_key" not in payload  # labels never enter agent-visible data
        docs = {doc["doc_id"]: doc for doc in payload["documents"]}
        for line in payload["lines"]:
            for field, prefix in (("additional_diagnosis_ref", "Documented diagnosis for "),
                                  ("distinct_specimen_ref", "Distinct specimen for "),
                                  ("repeat_test_ref", "Repeat test for ")):
                if line[field]:
                    assert re.search(rf"^{prefix}{re.escape(line['id'])}: .+\.$", docs[line[field]]["text"], re.M)
            if line["submission_receipt_ref"]:
                assert re.search(r"^Submission accepted \d{4}-\d\d-\d\d\.$", docs[line["submission_receipt_ref"]]["text"], re.M)


def test_recovery_needs_the_expected_action_on_the_labeled_line():
    labels = [{"claim_line_id": "L1", "scenario_code": "S-02", "expected_action": "corrected_claim",
               "expected_recovery": "75.00"}]
    def plan(action, amount="75"):
        return [{"proposal": {"claim_line_ids": ["L1"], "action": action, "expected_recovery_usd": amount}}]
    assert str(matched_amount(labels, plan("corrected_claim"))) == "75.00"
    assert matched_amount(labels, plan("payment_dispute")) == 0
    assert matched_amount([{**labels[0], "expected_recovery": "0.00", "expected_action": "accept_denial",
                            "scenario_code": "D-03"}], plan("appeal")) == 0
