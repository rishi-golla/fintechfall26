"""Display-only fields for the printable claim documents.

Claim facts (IDs, dates, codes, amounts) come from the stored claim. The demographic and
provider details a printed form needs are derived from the claim, so the same claim always
shows the same details. Agents never read this module's output.
"""
import random
from decimal import Decimal
from hashlib import sha256

FIRST = ("Jane", "Marcus", "Priya", "Luis", "Amara", "Daniel", "Sofia", "Henry", "Mei", "Omar", "Clara", "Trevor")
LAST = ("Hawthorne", "Patel", "Martinez", "Okafor", "Brennan", "Alvarez", "Whitfield", "Chen", "Lindqvist", "Rossi")
STREETS = ("Elm Ave", "Maple Dr", "Hillcrest Rd", "Park Blvd", "Lake View Ln", "Church St", "Sunset Way", "Mill Rd")
CITIES = (("Oakland", "946"), ("Fresno", "937"), ("San Diego", "921"), ("Sacramento", "958"), ("San Jose", "951"))
# Fictional plans only; no real insurer or government program is named on a printed form.
PAYERS = {
    "golden-state": ("Golden State Health Plan", "Sacramento CA 95814"),
    "pacific-shield": ("Pacific Shield Insurance", "San Francisco CA 94105"),
    "medicare-sim": ("Senior Health Program", "Los Angeles CA 90012"),
    "calcare-medicaid": ("CalCare Community Plan", "Fresno CA 93721"),
}
LAB = {"name": "Bayview Diagnostics", "street": "400 Lab Way", "city": "Oakland CA 94601",
       "npi": "9999104233", "tax_id": "99-4021877"}
# R73.9 is left out on purpose: where it matters, evidence says it was never on the submitted claim.
DIAGNOSES = ("E11.9", "Z00.00", "I10", "E78.5", "R53.83", "D64.9", "E03.9", "N39.0")
DESCRIPTIONS = {"80053": "Comprehensive metabolic panel", "85025": "CBC with differential",
                "81479": "Molecular pathology procedure", "87635": "SARS-CoV-2 amplified probe"}
AUTH_DENIALS = {"197", "15"}


def _cents(value):
    return None if value is None else int(Decimal(str(value)) * 100)


def build_form(claim_id, payer_id, member_id, payload):
    rng = random.Random(int(sha256(f"{claim_id}:{member_id}".encode()).hexdigest()[:16], 16))
    city, zip_prefix = rng.choice(CITIES)
    patient = {
        "name": f"{rng.choice(LAST)}, {rng.choice(FIRST)}",
        "birth_date": f"{rng.randrange(1941, 2006)}-{rng.randrange(1, 13):02d}-{rng.randrange(1, 29):02d}",
        "sex": rng.choice("FM"),
        "street": f"{rng.randrange(100, 9000)} {rng.choice(STREETS)}",
        "city": f"{city} CA {zip_prefix}{rng.randrange(100):02d}",
    }
    payer_name, payer_city = PAYERS.get(payer_id, (payer_id.replace("-", " ").title(), ""))
    diagnoses = rng.sample(DIAGNOSES, 2)
    lines = [{"cpt": line["cpt"], "description": DESCRIPTIONS.get(line["cpt"], "Laboratory service"),
              "units": line["units"], "charge_cents": _cents(line["charge"]),
              "diagnosis": diagnoses[min(index, 1)]}
             for index, line in enumerate(payload["lines"])]
    # An authorization number is printed only if the claim carried one: not on a missing-authorization denial.
    authorized = [line for line in payload["lines"]
                  if line.get("authorization_ref") and line.get("carc") not in AUTH_DENIALS]
    submitted = payload["submitted_at"][:10]
    return {
        "claim_id": claim_id, "member_id": member_id, "group_number": f"GRP-{rng.randrange(1000, 10000)}",
        "service_date": payload.get("service_date") or submitted, "submitted_date": submitted,
        "patient": patient,
        "payer": {"name": payer_name, "po_box": f"{rng.randrange(1000, 10000)}", "city": payer_city},
        "provider": LAB, "diagnoses": diagnoses,
        "authorization_number": "AUTH-" + authorized[0]["authorization_ref"].removeprefix("DOC-") if authorized else "",
        "lines": lines, "total_cents": sum(line["charge_cents"] for line in lines),
    }
