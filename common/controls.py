"""Deterministic checks at the investigation artifact boundary."""
import re
from decimal import Decimal
from hashlib import sha256


def verified_variance(workings):
    rate, units, patient, paid = (
        Decimal(str(workings[field])) for field in ("rate", "units", "patient_responsibility", "paid")
    )
    if any(not value.is_finite() or value < 0 for value in (rate, units, patient, paid)) or units < 1:
        raise ValueError("Invalid contract or remittance inputs")
    allowed = rate * units
    expected = allowed - patient
    variance = expected - paid
    tolerance = max(Decimal(5), abs(expected) * Decimal(".02"))
    if expected < 0 or any(Decimal(str(workings[field])) != value for field, value in
                           (("expected", expected), ("variance", variance), ("tolerance", tolerance))):
        raise ValueError("Remittance result does not reconcile with contract workings")
    return allowed, expected, paid, variance, tolerance


def verify_financial_result(result):
    """Reconcile the reported variance with the effective contract inputs."""
    allowed, expected, paid, variance, tolerance = verified_variance(result["workings"])
    kind = "underpayment" if variance > 0 else "overpayment"
    if (result["kind"] != kind or abs(variance) <= tolerance
            or Decimal(str(result["amount_usd"])) != abs(variance)):
        raise ValueError("Remittance result does not reconcile with contract workings")
    return {"allowed": str(allowed), "payer_payment": str(expected)}, {"payer_payment": str(paid)}


def citation_query(doc, ref):
    match = re.fullmatch(r"((?:DOC|CON|POL)-[\w-]+)#p([1-9]\d*):(\d+)-(\d+)", ref)
    if not match or match[1] != doc["doc_id"]:
        raise ValueError("Invalid document reference")
    text = doc["text"]
    page, start, end = map(int, match.groups()[1:])
    page_map = doc.get("page_map")
    if page_map:
        bounds = next((entry for entry in page_map if entry["page"] == page), None)
        if not bounds or not 0 <= bounds["start"] <= bounds["end"] <= len(text):
            raise ValueError("Citation page does not exist")
        text = text[bounds["start"]:bounds["end"]]
    elif page != 1:
        raise ValueError("Citation page does not exist")
    if not 0 <= start < end <= len(text):
        raise ValueError("Citation span does not exist")
    return text[start:end]


def resolve_span(doc, span, doc_id, query):
    """Return the exact cited text after verifying page bounds and content integrity."""
    digest = sha256(doc["text"].encode()).hexdigest()
    if doc["doc_id"] != doc_id or span["content_hash"] != digest or doc.get("content_hash", digest) != digest:
        raise ValueError("Document citation integrity check failed")
    excerpt = citation_query(doc, span["ref"])
    if excerpt.casefold() != query.casefold():
        raise ValueError("Citation span does not match the source")
    return excerpt


def supports_delta(delta, document_kind, excerpt):
    field, value = delta.field, str(delta.value)
    if field == "modifier":
        if document_kind != "result":
            return False
        if value == "59" and delta.support == "distinct_specimen":
            prefix = f"Distinct specimen for {delta.claim_line_id}: "
            return excerpt.startswith(prefix) and bool(re.fullmatch(r"[A-Za-z0-9 -]{1,60}\.",
                                                                     excerpt.removeprefix(prefix)))
        if value == "91" and delta.support == "repeat_test":
            prefix = f"Repeat test for {delta.claim_line_id}: collected at "
            if not excerpt.startswith(prefix):
                return False
            match = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d) and ([01]\d|2[0-3]):([0-5]\d)\.",
                                 excerpt.removeprefix(prefix))
            return bool(match and match.groups()[:2] != match.groups()[2:])
        return False
    if field == "icd10":
        return (document_kind == "requisition" and delta.support == "requisition"
                and bool(re.fullmatch(r"[A-Z][0-9][A-Z0-9](?:\.[A-Z0-9]{1,4})?", value))
                and excerpt.strip() in {f"Documented diagnosis {value}.",
                                        f"Documented diagnosis for {delta.claim_line_id}: {value}."})
    if field == "authorization_number":
        return (document_kind == "authorization" and delta.support == "authorization"
                and bool(re.fullmatch(r"[A-Z0-9-]{1,64}", value))
                and bool(re.search(rf"(?<![\w-]){re.escape(value)}(?![\w-])", excerpt)))
    if field in {"cpt", "units"} and delta.support == "source_record" and document_kind == "requisition":
        valid = (bool(re.fullmatch(r"(?:[0-9]{5}|[A-Z][0-9]{4})", value))
                 if field == "cpt" else isinstance(delta.value, int) and 1 <= delta.value <= 10000)
        return valid and excerpt.strip() == f"Ordered {field.upper()} for {delta.claim_line_id}: {value}"
    return False


def recovery_total(action, findings, deltas):
    corrected = {delta.claim_line_id for delta in deltas}
    blocked = {item.claim_line_id for item in findings if item.kind == "correct_denial"}
    amounts = {}
    for finding in findings:
        line, kind = finding.claim_line_id, finding.kind
        if line in blocked:
            continue
        eligible = (
            action == "appeal" and kind in {"improper_denial", "underpayment"}
            or action == "payment_dispute" and kind == "underpayment"
            or action == "corrected_claim" and line in corrected
            and kind in {"improper_denial", "lab_billing_error", "underpayment"}
            or action == "bill_secondary" and kind == "eligibility_issue"
        )
        if not eligible or not finding.amount_usd:
            continue
        if kind == "underpayment":
            verify_financial_result({"kind": kind, "amount_usd": finding.amount_usd,
                                     "workings": finding.workings})
        elif ("recovery" not in finding.workings or
              verified_variance(finding.workings["recovery"])[3] != finding.amount_usd):
            raise ValueError("Recovery finding has missing or inconsistent provenance")
        prior = amounts.setdefault(line, finding.amount_usd)
        if prior != finding.amount_usd:
            raise ValueError("Conflicting recovery amounts on a single line")
    return sum(amounts.values(), Decimal(0))


def validate_proposal_total(proposal, findings):
    from common.envelope import CorrectedClaimDraft

    if (len(set(proposal.finding_ids)) != len(proposal.finding_ids)
            or set(proposal.finding_ids) != {finding.finding_id for finding in findings}
            or any(finding.case_id != proposal.case_id or finding.claim_line_id not in proposal.claim_line_ids
                   for finding in findings)):
        raise ValueError("Proposal findings do not match its case and line scope")
    deltas = proposal.draft.delta if isinstance(proposal.draft, CorrectedClaimDraft) else ()
    if any(delta.claim_line_id not in proposal.claim_line_ids for delta in deltas):
        raise ValueError("Claim delta is outside the proposal")
    if proposal.expected_recovery_usd != recovery_total(proposal.action, findings, deltas):
        raise ValueError("Proposal total does not match supporting findings")
