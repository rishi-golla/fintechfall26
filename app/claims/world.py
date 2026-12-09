"""Seeded synthetic load corpus. Prices are fictitious cents."""
import random
from datetime import date, timedelta

AS_OF = date(2026, 11, 17)
PAYERS = ("golden-state", "pacific-shield", "medicare-sim", "calcare-medicaid")
# Charge ranges per procedure, in cents.
PRICES = {"80053": (1800, 14500), "85025": (1200, 7800), "81479": (45000, 480000), "87635": (5100, 19000)}
# Labels are benchmark expectations and never enter the runtime claim payload.
PATTERNS = (
    ("197", "authorization", "R-05"), ("50", "covered_diagnosis_on_order", "R-06"),
    ("97", "distinct_specimen", "R-04"), ("18", "repeat_collection", "R-07"),
    ("29", "timely_receipt", "R-08"), ("27", "secondary_coverage", "R-09"),
    ("", "", "R-02"), ("", "", "R-10"), ("", "", "R-11"),
)


def corpus(count, seed):
    rng = random.Random(seed)
    for i in range(count):
        hero = i == 0
        cid = "CLM-10423" if hero else f"CLM-{100000 + i}"
        lid = "LINE-42-A" if hero else f"{cid}-A"
        cpt = "81479" if hero else rng.choice(tuple(PRICES))
        rate = 542000 if hero else rng.randrange(*PRICES[cpt])
        dos = AS_OF - timedelta(days=rng.randrange(1, 91))
        submitted = dos
        deadline = AS_OF + timedelta(days=45)
        line = dict(id=lid, cpt=cpt,
                    units=1, rate=rate, patient=0, paid=rate, carc="", evidence={})
        lines = [line]
        expected = set()
        if hero:
            dos = date(2026, 9, 1)
            submitted = dos
            deadline = date(2027, 1, 1)
            line.update(paid=0, carc="197", evidence={"authorization":"DOC-AUTH-42"})
            lines.append(dict(id="LINE-42-B", cpt="80053", units=1, rate=10000,
                              patient=0, paid=6188, carc="", evidence={"contract":"CON-GS-B"}))
            expected.update(("R-01","R-02","R-03","R-05"))
        elif i % 60 < len(PATTERNS):
            code, doc, rule = PATTERNS[i % 60]
            expected.add(rule)
            if code:
                line.update(paid=0, carc=code, evidence={doc:f"DOC-{i}"})
                expected.add("R-01")
            elif rule == "R-02":
                # Pays 60-90%, always at least $5 short so the underpayment is outside tolerance.
                line["paid"] = min(rate * rng.randrange(60, 91) // 100, rate - 501)
            elif rule == "R-10":
                dos = submitted = AS_OF - timedelta(days=31)
                line["paid"] = None
            else:
                deadline = AS_OF + timedelta(days=3)
                # A few dollars short: inside tolerance, so only the deadline matters.
                line["paid"] = rate - rng.randrange(35, 480)
        yield dict(claim_id=cid, case_id="CASE-0042" if hero else f"CASE-{100000+i}",
                   payer=PAYERS[0] if hero else rng.choice(PAYERS),
                   member="MBR-42" if hero else f"MBR-{rng.randrange(10000)}",
                   dos=str(dos), submitted=str(submitted), deadline=str(deadline),
                   history=False, lines=lines), expected
