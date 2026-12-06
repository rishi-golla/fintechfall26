"""Deterministic synthetic fixtures. No real patient data or licensed descriptions."""

import random
from datetime import UTC, datetime, timedelta

SCENARIOS = [
    "clean",
    "denied",
    "underpaid",
    "partial",
    "bundling",
    "auth",
    "diagnosis",
    "correct_denial",
    "within_tolerance",
    "patient_responsibility",
]


def generate(count=500, seed=42):
    rng = random.Random(seed)
    epoch = datetime(2026, 1, 1, tzinfo=UTC)
    for i in range(count):
        kind = SCENARIOS[i % len(SCENARIOS)]
        claim_id = f"CLM-{seed}-{i:05d}"
        line = {
            "id": f"LINE-{seed}-{i:05d}-1",
            "cpt": "80053",
            "units": 1,
            "charge": "150.00",
            "contract_rate": "100.00",
            "paid": "100.00",
        }
        if kind in {
            "denied",
            "partial",
            "bundling",
            "auth",
            "diagnosis",
            "correct_denial",
        }:
            line.update(
                paid="0.00",
                carc={
                    "bundling": "97",
                    "auth": "197",
                    "diagnosis": "50",
                    "correct_denial": "27",
                }.get(kind, "16"),
            )
        if kind == "underpaid":
            line["paid"] = "70.00"
        if kind == "within_tolerance":
            line["paid"] = "97.00"
        if kind == "patient_responsibility":
            line.update(paid="80.00", patient_responsibility="20.00")
        # Fixture pointers; full stored document/citation contracts are a later integration.
        if kind == "auth":
            line["authorization_ref"] = f"FIXTURE:auth:{claim_id}"
        if kind == "diagnosis":
            line["additional_diagnosis_ref"] = f"FIXTURE:req:{claim_id}"
        if kind == "bundling":
            line["distinct_specimen_ref"] = f"FIXTURE:specimen:{claim_id}"
        lines = [line]
        if kind == "partial":
            lines.append(
                {
                    "id": f"LINE-{seed}-{i:05d}-2",
                    "cpt": "85025",
                    "units": 1,
                    "charge": "50.00",
                    "contract_rate": "25.00",
                    "paid": "25.00",
                }
            )
        ts = (epoch + timedelta(days=rng.randrange(90))).isoformat()
        yield {
            "event_id": f"EVT-{seed}-{i:05d}",
            "type": "claim.submitted",
            "ts": ts,
            "sim_ts": ts,
            "claim_id": claim_id,
            "source": "sim",
            "history": False,
            "payload": {
                "id": claim_id,
                "payer_id": f"PAY-{rng.randrange(1, 5):02d}",
                "patient_id": f"SYN-{seed}-{i:05d}",
                "submitted_at": ts,
                "lines": lines,
            },
        }
