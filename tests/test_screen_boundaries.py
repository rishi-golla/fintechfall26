import unittest
from copy import deepcopy

from app.claims.screen import screen
from app.claims.world import AS_OF, corpus


class ContractBoundaries(unittest.TestCase):
    def test_variance_threshold_and_patient_share(self):
        claim, _ = next(corpus(1, 42))
        claim["lines"] = [deepcopy(claim["lines"][1])]
        line = claim["lines"][0]
        for rate, units, patient, paid, flagged in (
            (20000, 1, 0, 19500, False), (20000, 1, 0, 19499, True),
            (60000, 2, 20000, 98000, False), (60000, 2, 20000, 97999, True),
            (20000, 1, 0, 30000, False),
        ):
            with self.subTest(paid=paid):
                line.update(rate=rate, units=units, patient=patient, paid=paid)
                self.assertEqual(bool(screen(claim, AS_OF)["reasons"]), flagged)
