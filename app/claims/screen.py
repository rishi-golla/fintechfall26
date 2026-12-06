"""Deterministic intake screening. All monetary inputs are integer cents."""
from datetime import date

VERSION = "screen-1"
DENIALS = {"15", "16", "18", "22", "27", "29", "31", "50", "97", "151", "197"}
PRIORS = dict(zip((f"R-{i:02}" for i in range(1, 12)),
                  (.5, .95, .65, .7, .9, .8, .7, .85, .65, .5, .6)))


def screen(claim, as_of):
    results = []
    line_risk = {}
    days = (date.fromisoformat(claim["deadline"]) - as_of).days
    for line in claim["lines"]:
        refs = line["evidence"]
        expected = max(0, line["rate"] * line["units"] - line["patient"])
        delta = max(0, expected - (line["paid"] or 0))
        code = line["carc"]
        denied = line["paid"] == 0 and code in DENIALS
        rules = []
        if denied:
            rules.append("R-01")
            if any((other["paid"] or 0) > 0 for other in claim["lines"]):
                rules.append("R-03")
            for rule, codes, evidence in (
                ("R-04", {"97"}, "distinct_specimen"),
                ("R-05", {"197", "15"}, "authorization"),
                ("R-06", {"50"}, "covered_diagnosis_on_order"),
                ("R-07", {"18"}, "repeat_collection"),
                ("R-08", {"29"}, "timely_receipt"),
                ("R-09", {"27", "31"}, "secondary_coverage"),
            ):
                if code in codes and evidence in refs:
                    rules.append(rule)
        elif line["paid"] is not None and delta > 500 and delta * 100 > expected * 2:
            rules.append("R-02")
        if line["paid"] is None and (as_of - date.fromisoformat(claim["submitted"])).days >= 30:
            rules.append("R-10")
        if delta and 0 <= days <= 14:
            rules.append("R-11")
        if rules:
            line_risk[line["id"]] = delta
        for rule in rules:
            results.append(dict(rule=rule, line_id=line["id"], cents=delta,
                                evidence_refs=[line["id"], *refs.values()]))
    priority = "P0" if 0 <= days <= 14 else "P1"
    # Count overlapping findings once per line, using its strongest recovery prior.
    score = sum(amount * max(PRIORS[r["rule"]] for r in results if r["line_id"] == line_id)
                for line_id, amount in line_risk.items())
    return dict(version=VERSION, reasons=results, risk_cents=sum(line_risk.values()),
                priority=priority, score=round(score * (2 if priority == "P0" else 1)))
