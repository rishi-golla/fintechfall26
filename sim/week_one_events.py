"""Emit a repeatable Week 1 claim/remit fixture as JSON Lines.

Run: python sim/week_one_events.py --seed 42 > events.jsonl
All payer contracts in this fixture assume a synthetic $200 unit rate. The first ten claims are stable examples
covering underpayments, tolerance boundaries, and clean paid controls. This is
intake data for the database seed, not an adjudication or screening engine.
"""

import argparse
import json
import random
from datetime import datetime, timedelta, timezone
from decimal import Decimal

START = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
TEST_CODES = ("80053", "85025", "84443")
FIXED_PAID = ("120", "200", "195", "194.99", "0", "160", "200", "199", "100", "180")


def generate(seed):
    rng = random.Random(seed)
    for index in range(500):
        fixed = index < len(FIXED_PAID)
        number = 1042 + index
        claim_id = f"CLM-{number}"
        payer = 1 + (index % 4 if fixed else rng.randrange(4))
        code = TEST_CODES[index % 3 if fixed else rng.randrange(3)]
        patient = f"MEM-{number}"
        service = START + timedelta(days=index if fixed else rng.randrange(90))
        line_id = f"{claim_id}-01"
        rate = Decimal(200)
        paid = Decimal(FIXED_PAID[index]) if fixed else rate
        claim = {
            "member_id": patient,
            "payer_id": f"PAY-{payer}",
            "date_of_service": service.date().isoformat(),
            "lines": [{"line_id": line_id, "cpt": code, "units": 1, "billed": "250.00"}],
        }
        remit = {
            "payer_id": f"PAY-{payer}",
            "lines": [
                {
                    "line_id": line_id,
                    "paid": format(paid, ".2f"),
                    "patient_responsibility": "0.00",
                    "adjustments": [
                        {"group": "CO", "carc": "45", "amount": format(Decimal(250) - paid, ".2f")}
                    ],
                }
            ],
        }
        for kind, days, payload in (("claim.submitted", 1, claim), ("remit.received", 8, remit)):
            timestamp = (service + timedelta(days=days)).isoformat()
            yield {
                "event_id": f"EVT-{number}-{kind}",
                "type": kind,
                "ts": timestamp,
                "sim_ts": timestamp,
                "claim_id": claim_id,
                "payload": payload,
                "source": "sim",
                "history": True,
            }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    for event in generate(parser.parse_args().seed):
        print(json.dumps(event))
