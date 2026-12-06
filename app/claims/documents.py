"""Synthetic evidence for the load corpus, including page spans for the demo."""
from decimal import Decimal
from hashlib import sha256


def documents(claim):
    for line in claim["lines"]:
        for kind, document_id in line["evidence"].items():
            subject = f"{claim['member']} / {line['cpt']} / service {claim['dos']}"
            if kind == "authorization":
                text = f"Authorization {document_id} covers {subject}. Effective on date of service."
            elif kind == "contract":
                rate = Decimal(line["rate"]) / 100
                text = f"Contract for {claim['payer']}. CPT {line['cpt']}: USD {rate:.2f} per unit on {claim['dos']}."
            else:
                text = f"{kind.replace('_', ' ').capitalize()} recorded for {subject}."
            text = f"SYNTHETIC\n{text}"
            yield dict(doc_id=document_id, claim_id=claim["claim_id"], kind=kind, text=text,
                       page_map=[dict(page=1, start=0, end=len(text))],
                       content_hash=sha256(text.encode()).hexdigest())
