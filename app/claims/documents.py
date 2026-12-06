"""Synthetic evidence for the load corpus.

Every record is "Label: value" lines so the website can render a form layout and the
deterministic controls can quote one exact sentence as a citation. Kinds follow what the
investigation controls expect (requisition, result, submission_receipt, coverage ...).
"""
from decimal import Decimal
from hashlib import sha256

# Evidence key used by screening -> stored document kind.
STORED_KIND = {
    "authorization": "authorization",
    "contract": "contract",
    "covered_diagnosis_on_order": "requisition",
    "distinct_specimen": "result",
    "repeat_collection": "result",
    "timely_receipt": "submission_receipt",
    "secondary_coverage": "coverage",
}
DIAGNOSIS = "R73.9"


def _header(title, claim, line):
    return (f"SYNTHETIC {title}\nMember: {claim['member']}\nProcedure (CPT): {line['cpt']}\n"
            f"Service date: {claim['dos']}\n")


def documents(claim):
    for line in claim["lines"]:
        for kind, document_id in line["evidence"].items():
            if kind == "authorization":
                text = (_header("AUTHORIZATION LETTER", claim, line)
                        + f"Authorization number: AUTH-{document_id.removeprefix('DOC-')}\n"
                        f"Payer: {claim['payer']}\nStatus: Approved, effective on the date of service")
            elif kind == "contract":
                rate = Decimal(line["rate"]) / 100
                text = (f"SYNTHETIC PAYER CONTRACT\nPayer: {claim['payer']}\nProcedure (CPT): {line['cpt']}\n"
                        f"Allowed per unit: USD {rate:.2f}\nEffective: {claim['dos']}")
            elif kind == "covered_diagnosis_on_order":
                text = (_header("LAB REQUISITION", claim, line)
                        + f"Documented diagnosis for {line['id']}: {DIAGNOSIS}.\n"
                        "Note: this diagnosis was not reported on the submitted claim.")
            elif kind == "distinct_specimen":
                text = (_header("LAB RESULT REPORT", claim, line)
                        + f"Distinct specimen for {line['id']}: SPEC-B.\n"
                        "Specimen register lists SPEC-A and SPEC-B as separate collections.")
            elif kind == "repeat_collection":
                text = (_header("LAB RESULT REPORT", claim, line)
                        + f"Repeat test for {line['id']}: collected at 08:00 and 14:00.\n"
                        "The repeat collection was medically ordered.")
            elif kind == "timely_receipt":
                text = (f"SYNTHETIC SUBMISSION RECEIPT\nClaim: {claim['claim_id']}\n"
                        f"Submission accepted {claim['submitted']}.\n"
                        "The payer acknowledged receipt within the filing window.")
            elif kind == "secondary_coverage":
                text = (_header("ELIGIBILITY RECORD", claim, line)
                        + "Alternate primary coverage was active on the date of service.\n"
                        "Verify payer order and bill that payer first.")
            else:
                text = f"SYNTHETIC {kind.replace('_', ' ').upper()}\nRecorded for member {claim['member']}."
            yield dict(doc_id=document_id, claim_id=claim["claim_id"], kind=STORED_KIND.get(kind, kind),
                       text=text, page_map=[dict(page=1, start=0, end=len(text))],
                       content_hash=sha256(text.encode()).hexdigest())
