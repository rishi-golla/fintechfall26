"""Adapt main's expanded corpus and stored evidence to our canonical dollar envelope."""

from decimal import Decimal

from app.claims.documents import documents
from app.claims.world import AS_OF, corpus
from screening.rules import REF_FIELDS


def generate_extended(count=500, seed=42):
    for raw, _expected in corpus(count, seed):
        # Isolate seeds; canonical hero IDs retained for seed 42.
        hero = raw["case_id"] == "CASE-0042" and seed == 42
        if not hero:
            old_id = raw["claim_id"]
            raw["claim_id"] = f"CLM-X{seed}-" + old_id.removeprefix("CLM-")
            raw["case_id"] = "CASE-" + raw["claim_id"].removeprefix("CLM-")
            for i, line in enumerate(raw["lines"]):
                line["id"] = f"LINE-{raw['claim_id'][4:]}-{i + 1}"
                line["evidence"] = {
                    kind: f"DOC-{raw['claim_id'][4:]}-{i}-{kind}" for kind in line["evidence"]
                }
        docs = list(documents(raw))
        policy_id = f"POL-{raw['claim_id'][4:]}"
        docs.append(
            {
                "doc_id": policy_id,
                "kind": "policy",
                "text": "SYNTHETIC fixture policy. Authorization is required on authorization-denial lines. "
                "Fixture contracts specify the per-unit allowed rate; this is not a real payer policy.",
            }
        )
        lines = []
        for line in raw["lines"]:

            def dollars(value):
                return None if value is None else str(Decimal(value) / 100)

            converted = {
                "id": line["id"],
                "cpt": line["cpt"],
                "units": line["units"],
                "charge": dollars(line["rate"] * line["units"]),
                "contract_rate": dollars(line["rate"]),
                "patient_responsibility": dollars(line["patient"]),
                "paid": dollars(line["paid"]),
                "carc": line["carc"] or None,
                "authorization_required": line["carc"] in {"197", "15"},
            }
            for kind, field in REF_FIELDS.items():
                converted[field] = line["evidence"].get(kind)
            lines.append(converted)
        ts = raw["submitted"] + "T00:00:00Z"
        yield {
            "event_id": "EVT-" + raw["claim_id"],
            "type": "claim.submitted",
            "ts": ts,
            "sim_ts": str(AS_OF) + "T00:00:00Z",
            "claim_id": raw["claim_id"],
            "source": "sim",
            "history": False,
            "payload": {
                "id": raw["claim_id"],
                "case_id": raw["case_id"],
                "payer_id": raw["payer"],
                "patient_id": raw["member"],
                "submitted_at": ts,
                "service_date": raw["dos"],
                "as_of": str(AS_OF),
                "filing_deadline": raw["deadline"],
                "lines": lines,
                "documents": [{k: d[k] for k in ("doc_id", "kind", "text")} for d in docs],
            },
        }
