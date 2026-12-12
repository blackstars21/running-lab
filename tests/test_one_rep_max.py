"""Tests for the estimated one-rep max, using made-up sets you can check by hand."""
import unittest

import pandas as pd

from tests.test_tcx import load_app_functions


class OneRepMaxTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.estimate = staticmethod(load_app_functions()["estimate_1rm"])

    def run_sets(self, *rows):
        return self.estimate(pd.DataFrame(rows, columns=["set_type", "weight_kg", "reps"]))

    def test_two_hand_checked_examples(self):
        est = self.run_sets(("normal", 60, 10),   # 60 x (1 + 10/30) = 80
                            ("normal", 100, 6))   # 100 x (1 + 6/30) = 120
        self.assertAlmostEqual(est.iloc[0], 80.0)
        self.assertAlmostEqual(est.iloc[1], 120.0)

    def test_single_rep_is_the_weight_and_unusable_sets_are_blank(self):
        est = self.run_sets(("normal", 90, 1), ("warmup", 40, 5), ("normal", 20, 15), ("normal", None, 8))
        self.assertEqual(est.iloc[0], 90)
        self.assertTrue(est.iloc[1:].isna().all())


if __name__ == "__main__":
    unittest.main()
