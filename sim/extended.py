"""Adapt the seeded corpus to the PRD scenario taxonomy (section 13): every planted scenario
and clean decoy, with the supporting records its investigation needs and an answer key.

The answer key is returned separately and is stored only in the answer_key schema; it never
enters the claim payload that agents can read.
"""

from decimal import Decimal

from app.claims.documents import documents
from app.claims.world import AS_OF, corpus
from screening.rules import REF_FIELDS

VERSION = "V5"
DECOYS = {9: "D-01", 10: "D-02", 11: "D-03", 12: "D-04", 13: "S-08"}
DECOY_CARC = {"D-01": "27", "D-02": "18", "D-03": "50", "D-04": "29", "S-08": "151"}
DECOY_NOTE = {
    "D-01": "Coverage terminated before service; no other coverage is on file.",
    "D-02": "Both submissions refer to the same specimen and collection time.",
    "D-03": "No covered supporting diagnosis is present in the requisition or records.",
    "D-04": "The appeal window expired before the simulated current date.",
    "S-08": "Units exceed the payer MUE of 10; additional units have no supporting documentation.",
}
# carc -> (scenario, expected finding kind, expected action)
PLANTED = {
    "197": ("S-01", "improper_denial", "appeal"),
    "50": ("S-02", "lab_billing_error", "corrected_claim"),
    "97": ("S-04", "lab_billing_error", "corrected_claim"),
    "18": ("S-05", "lab_billing_error", "corrected_claim"),
    "29": ("S-06", "improper_denial", "appeal"),
    "27": ("S-07", "eligibility_issue", "bill_secondary"),
}
DECOY_EXPECTED = {"D-01": "eligibility_issue", "D-02": "lab_billing_error", "D-03": "correct_denial",
                  "D-04": "none", "S-08": "coding_edit"}


def money(cents):
    return f"USD {Decimal(cents) / 100:.2f}"


def generate_extended(count=500, seed=42):
    for index, (raw, _expected) in enumerate(corpus(count, seed)):
        decoy = DECOYS.get(index % 60)
        if decoy:
            line = raw["lines"][0]
            line.update(paid=0, carc=DECOY_CARC[decoy], evidence={})
            if decoy == "D-04":
                raw["deadline"] = "2026-01-01"
            if decoy == "S-08":
                # Excess units happen on routine tests, not on thousand-dollar molecular ones.
                line.update(units=12, cpt="85025", rate=1200 + line["rate"] % 4800)
        # Versioned IDs keep new documents from conflicting with immutable earlier batches.
        raw["claim_id"] = f"CLM-{VERSION}-X{seed}-" + raw["claim_id"].removeprefix("CLM-")
        raw["case_id"] = "CASE-" + raw["claim_id"].removeprefix("CLM-")
        suffix = raw["claim_id"][4:]
        for i, line in enumerate(raw["lines"]):
            line["id"] = f"LINE-{suffix}-{i + 1}"
            line["evidence"] = {kind: f"DOC-{suffix}-{i}-{kind}" for kind in line["evidence"]}
            line["evidence"].setdefault("contract", f"CON-{line['id']}")
        docs = list(documents(raw))
        if decoy:
            docs.append({"doc_id": f"DOC-{suffix}-record", "kind": "clinical_record",
                         "text": "SYNTHETIC CLINICAL RECORD\nMember: " + raw["member"] + "\nFinding: "
                                 + DECOY_NOTE[decoy]})
        for idx, line in enumerate(raw["lines"]):
            paid_text = "pending" if line["paid"] is None else money(line["paid"])
            docs.append({"doc_id": f"DOC-{suffix}-{idx}-era", "kind": "remittance",
                         "text": f"SYNTHETIC REMITTANCE ADVICE (ERA)\nPayer: {raw['payer']}\nClaim: {raw['claim_id']}\n"
                                 f"Line: {line['id']}\nProcedure (CPT): {line['cpt']}\nUnits: {line['units']}\n"
                                 f"Billed: {money(line['rate'] * line['units'])}\nPaid: {paid_text}\n"
                                 f"Adjustment reason (CARC): {line['carc'] or 'none'}"})
        docs.append({"doc_id": f"DOC-{suffix}-837p", "kind": "claim_form",
                     "text": f"SYNTHETIC CLAIM FORM (CMS-1500 STYLE)\nBilling provider: Bayview Diagnostics\n"
                             f"Payer: {raw['payer']}\nClaim: {raw['claim_id']}\nMember: {raw['member']}\n"
                             f"Service date: {raw['dos']}\n" +
                             "\n".join(f"Line {i + 1}: CPT {line['cpt']}, units {line['units']}, "
                                       f"charge {money(line['rate'] * line['units'])}"
                                       for i, line in enumerate(raw["lines"]))})
        docs.append({"doc_id": f"DOC-{suffix}-requisition", "kind": "requisition",
                     "text": f"SYNTHETIC LAB REQUISITION\nOrdering lab: Bayview Diagnostics\nMember: {raw['member']}\n"
                             f"Ordered tests (CPT): {', '.join(line['cpt'] for line in raw['lines'])}\n"
                             f"Service date: {raw['dos']}"})
        docs.append({"doc_id": f"POL-{suffix}", "kind": "policy",
                     "text": "SYNTHETIC fixture policy. Authorization is required on authorization-denial lines. "
                             "Fixture contracts specify the per-unit allowed rate; this is not a real payer policy."})
        lines = []
        for line in raw["lines"]:
            def dollars(value):
                return None if value is None else str(Decimal(value) / 100)

            converted = {
                "id": line["id"], "cpt": line["cpt"], "units": line["units"],
                "charge": dollars(line["rate"] * line["units"]), "contract_rate": dollars(line["rate"]),
                "patient_responsibility": dollars(line["patient"]), "paid": dollars(line["paid"]),
                "carc": line["carc"] or None, "duplicate": decoy == "D-02",
                "diagnosis_covered": decoy != "D-03",
                "authorization_required": line["carc"] in {"197", "15"},
            }
            for kind, field in REF_FIELDS.items():
                converted[field] = line["evidence"].get(kind)
            lines.append(converted)
        answer_key = []
        for line in raw["lines"]:
            code = line["carc"]
            expected = max(0, line["rate"] * line["units"] - line["patient"] - (line["paid"] or 0))
            tolerance = max(500, (line["rate"] * line["units"] - line["patient"]) // 50)
            if decoy:
                scenario, kind, action, delta = decoy, DECOY_EXPECTED[decoy], "accept_denial", 0
            elif line["paid"] is None:
                scenario, kind, action, delta = "pending_remittance", "none", "no_action", 0
            elif code in PLANTED:
                scenario, kind, action = PLANTED[code]
                delta = expected
            elif expected > tolerance:
                scenario, kind, action, delta = "S-03", "underpayment", "payment_dispute", expected
            else:
                scenario, kind, action, delta = "D-05", "none", "no_action", 0
            answer_key.append({"claim_line_id": line["id"], "scenario_code": scenario,
                               "scenario": f"{line['id']}:{scenario}", "expected_kind": kind,
                               "expected_action": action, "expected_recovery": str(Decimal(delta) / 100)})
        ts = raw["submitted"] + "T00:00:00Z"
        payload = {
            "id": raw["claim_id"], "case_id": raw["case_id"], "payer_id": raw["payer"],
            "patient_id": raw["member"], "submitted_at": ts, "service_date": raw["dos"],
            "as_of": str(AS_OF), "filing_deadline": raw["deadline"], "lines": lines,
            "documents": [{k: d[k] for k in ("doc_id", "kind", "text")} for d in docs],
        }
        # Coverage facts are claim-level in the envelope: S-07 has an alternate payer, D-01 has none.
        if any(line["evidence"].get("secondary_coverage") for line in raw["lines"]):
            payload.update(eligible=False, payer_order="secondary")
        elif decoy == "D-01":
            payload.update(eligible=False, payer_order="none")
        yield {
            "event_id": "EVT-" + raw["claim_id"], "type": "claim.submitted", "ts": ts,
            "sim_ts": str(AS_OF) + "T00:00:00Z", "claim_id": raw["claim_id"], "source": "sim",
            "history": False, "payload": payload, "answer_key": answer_key,
        }
