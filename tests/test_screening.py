from copy import deepcopy
from decimal import Decimal

import pytest

from app.schemas.claims import IntakeEnvelope
from screening.rules import screen, total_risk
from sim.generator import generate


@pytest.mark.parametrize(
    "index,expected",
    [
        (0, set()),
        (1, {"R-01"}),
        (2, {"R-02"}),
        (3, {"R-01", "R-03"}),
        (4, {"R-01", "R-04"}),
        (5, {"R-01", "R-05"}),
        (6, {"R-01", "R-06"}),
        (7, {"R-01"}),
        (8, set()),
        (9, set()),
    ],
)
def test_scenarios(index, expected):
    event = IntakeEnvelope.model_validate(list(generate(10))[index])
    findings = screen(event.payload)
    assert {x["rule"] for x in findings} == expected
    if len(expected) > 1:
        assert total_risk(findings) == Decimal(100)


def test_seed_reproducible():
    assert list(generate(10, 42)) == list(generate(10, 42))
    assert list(generate(10, 42)) != list(generate(10, 43))


def test_reject_negative_amount_and_mismatched_ids():
    raw = next(generate())
    bad = deepcopy(raw)
    bad["payload"]["lines"][0]["paid"] = "-1"
    with pytest.raises(ValueError):
        IntakeEnvelope.model_validate(bad)
    bad = deepcopy(raw)
    bad["claim_id"] = "CLM-wrong"
    with pytest.raises(ValueError):
        IntakeEnvelope.model_validate(bad)
