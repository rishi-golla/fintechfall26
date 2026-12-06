"""Synthetic Claims API responses; keep the answer key out of the runtime."""
from decimal import Decimal
from hashlib import sha256

from common.envelope import TaskEnvelope

POLICY = "POL-GS-01#authorization"
DOC = "DOC-AUTH-42"


def hero(case_id="CASE-0042", **overrides):
    subject = {
        "payer_id": "golden-state", "member_id": "MBR-42", "dos": "2026-09-01", "as_of": "2026-11-17",
        "claim_line_ids": ["LINE-42-A", "LINE-42-B"], "cpt": "81479", "carc": "197",
        "icd_list": ["Z80.3"], "screen_reasons": ["missing_auth", "underpayment", "documentation"],
        "required_kinds": ["authorization"], "filing_deadline": "2027-01-01",
        "lines": [{"id": "LINE-42-A", "cpt": "81479", "carc": "197", "units": 1, "paid": "0", "rate": "5420"},
                  {"id": "LINE-42-B", "cpt": "80053", "carc": "", "units": 1, "paid": "61.88", "rate": "100"}],
    }
    subject.update(overrides)
    return TaskEnvelope(task_type="investigate_case", case_id=case_id, claim_id="CLM-10423",
                        display_id=case_id, subject=subject)


def remit_document(line):
    return {"doc_id": "DOC-REMIT-" + line["id"], "kind": "remittance",
            "text": f"{line['id']} paid USD {line['paid']} with CARC {line.get('carc', '')}."}


def fixture_documents(env):
    subject = env.subject
    authorization = {
        "doc_id": DOC, "kind": "authorization",
        "text": f"Authorization AUTH-0042 on file for {subject.get('cpt', '')}.",
    }
    docs = subject.get("documents")
    if docs is None:
        docs = [authorization] if subject.get("authorization_on_file", True) and (
            str(subject.get("carc")) in {"197", "15"} or "authorization" in subject.get("required_kinds", [])
        ) else []
    return [*docs, *(remit_document(line) for line in subject.get("lines", []))]


def full_ref(doc):
    return f"{doc['doc_id']}#p1:0-{len(doc['text'])}"


def tool_result(name, args, env):
    subject = env.subject
    auth = subject.get("authorization_on_file", True)
    docs = fixture_documents(env)
    remit_refs = {line["id"]: full_ref(remit_document(line)) for line in subject.get("lines", [])}
    if name == "get_eligibility":
        return {"active": subject.get("eligible", True)}
    if name == "get_coverage_order":
        return {"payer_order": subject.get("payer_order", "primary"),
                "secondary_recovery": subject.get("secondary_recovery"),
                "policy_refs": ["POL-GS-01#coverage-order"],
                "evidence_refs": subject.get("coverage_refs", [])}
    if name == "get_authorizations":
        return {"on_file": auth, "valid_on_dos": auth, "policy_refs": [POLICY],
                "denied_amount_usd": subject.get("denied_amount_usd", "5420") if auth else "0"}
    if name in {"get_payer_policy", "search_policy_text"}:
        return {"authorization_required": subject.get("authorization_required", True), "policy_refs": [POLICY]}
    if name == "check_dx_coverage":
        covered_codes = subject.get("covered_codes")
        covered = (bool(set(covered_codes) & set(args["icd_list"])) if covered_codes is not None
                   else subject.get("diagnosis_covered", True))
        return {"covered": covered, "policy_refs": ["POL-GS-01#diagnosis"]}
    if name == "recompute_line":
        line = next(line for line in subject["lines"] if line["id"] == args["claim_line_id"])
        rate, paid, patient = map(Decimal, (line["rate"], line["paid"], line.get("patient", "0")))
        expected = rate * Decimal(str(line["units"])) - patient
        delta = expected - paid
        tolerance = max(Decimal(5), abs(expected) * Decimal(".02"))
        kind = None
        if not line.get("denied", bool(line.get("carc") and not paid)) and abs(delta) > tolerance:
            kind = "underpayment" if delta > 0 else "overpayment"
        return {"kind": kind, "amount_usd": str(abs(delta)) if kind else "0",
                "policy_refs": ["POL-GS-01#rates"], "evidence_refs": [remit_refs[line["id"]]],
                "workings": {"rate": str(rate), "units": line["units"], "patient_responsibility": str(patient),
                             "expected": str(expected), "paid": str(paid), "variance": str(delta),
                             "tolerance": str(tolerance), "dos": subject.get("dos")}}
    if name == "get_contract_rate":
        return {"rate": next((line["rate"] for line in subject["lines"] if line["cpt"] == args["cpt"]), None)}
    if name == "find_duplicates":
        return {"duplicate": args["claim_line_id"] in subject.get("duplicate_lines", []),
                "evidence_refs": [remit_refs[args["claim_line_id"]]]}
    if name == "check_ncci_ptp":
        return {"incorrect_bundling": subject.get("incorrect_bundling", False)}
    if name == "check_mue":
        return {"exceeded": args["units"] > subject.get("mue_limit", 10),
                "evidence_refs": [remit_refs[line["id"]] for line in subject["lines"] if line["cpt"] == args["cpt"]],
                "policy_refs": ["POL-GS-01#units"]}
    if name == "reconcile_remit":
        return {"claim_id": env.claim_id, "carc": subject.get("carc"),
                "discrepancies": subject.get("remit_discrepancies", [])}
    if name == "list_documents":
        return {"documents": docs if not subject.get("missing_document") else []}
    if name == "get_document":
        item = next(item for item in docs if item["doc_id"] == args["doc_id"])
        return {**item, "content_hash": sha256(item["text"].encode()).hexdigest()}
    if name == "find_span":
        doc = next(item for item in docs if item["doc_id"] == args["doc_id"])
        start = doc["text"].casefold().find(args["query"].casefold())
        if start < 0:
            return {}
        return {"ref": f"{doc['doc_id']}#p1:{start}-{start + len(args['query'])}",
                "content_hash": sha256(doc["text"].encode()).hexdigest()}
    if name == "check_packet":
        available = {item["kind"] for item in docs} if not subject.get("missing_document") else set()
        missing = sorted(set(args["required_kinds"]) - available)
        packet = {"missing": missing, "inconsistent": subject.get("inconsistent_documents", []),
                  "policy_refs": ["POL-GS-01#timely-filing" if subject.get("timely_submission")
                                  else "POL-GS-01#documentation"],
                  "supported_deltas": subject.get("documented_deltas", []),
                  "timely_submission": subject.get("timely_submission"), "abn_ref": subject.get("abn_ref")}
        if subject.get("fixture_corrected_claim") and not missing:
            packet["supported_deltas"] = [{
                "claim_line_id": subject["claim_line_ids"][0], "field": "authorization_number",
                "value": "AUTH-0042", "support": "authorization",
                "evidence_ref": full_ref(next(item for item in docs if item["doc_id"] == DOC)),
            }]
        return packet
    if name == "request_documentation":
        return {"request_id": f"{env.case_id}:{args['kind']}"}
    raise KeyError(name)
