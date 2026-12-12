"""Tests for comparing two training blocks, using made-up data where the truth is known.

Run this file on its own to see the plain-words results:  python -m tests.test_compare_blocks
"""
import unittest

import numpy as np

from tests.test_tcx import load_app_functions

app = load_app_functions()
compare, explain = app["compare_blocks"], app["explain_comparison"]


def made_up_blocks(effect, seed, n=12):
    """Two blocks of n lifting sessions: usually 60 kg, give or take 2; block B has `effect` kg added."""
    rng = np.random.default_rng(seed)
    return rng.normal(60, 2, n), rng.normal(60 + effect, 2, n)


def share_called_different(effect, repeats=2000):
    return np.mean([compare(*made_up_blocks(effect, seed))["verdict"] != "no clear difference"
                    for seed in range(repeats)])


class CompareBlocksTest(unittest.TestCase):
    def test_finds_a_planted_effect(self):
        result = compare(*made_up_blocks(effect=3, seed=1))
        self.assertEqual(result["verdict"], "higher")
        self.assertTrue(result["low"] < 3 < result["high"])

    def test_says_no_clear_difference_when_there_is_none(self):
        self.assertEqual(compare(*made_up_blocks(effect=0, seed=1))["verdict"], "no clear difference")

    def test_holds_up_over_many_made_up_datasets(self):
        self.assertGreater(share_called_different(3), 0.9)    # real effect: nearly always found
        self.assertLess(share_called_different(0), 0.07)      # no effect: rarely a false alarm

    def test_verdict_sentences_come_from_the_templates(self):
        unclear = {"verdict": "no clear difference", "diff": 1.1, "low": -0.4, "high": 2.6}
        self.assertEqual(explain(unclear, "kg", "week"),
                         "Block B averaged 1.1 kg more per week than block A, but the margin of uncertainty "
                         "(-0.4 to +2.6 kg) includes zero, so there is no clear difference.")
        clear = {"verdict": "lower", "diff": -2.0, "low": -3.0, "high": -1.0}
        self.assertEqual(explain(clear, "km", "week", smallest=0.5),
                         "Block B averaged 2.0 km less per week than block A, and the margin of uncertainty "
                         "(-3.0 to -1.0 km) does not include zero, so there is a clear difference. "
                         "The whole margin is at least the 0.5 km that matters to you.")

    def test_identical_values_are_not_called_certain(self):
        result = compare([60, 60, 60, 60], [62.5, 62.5, 62.5, 62.5])
        self.assertEqual(result["verdict"], "no margin")
        self.assertIn("cannot be estimated", explain(result, "kg", "session"))

    def test_a_second_decimal_where_rounding_would_mislead(self):
        result = {"verdict": "higher", "diff": 1.0, "low": 0.46, "high": 1.54}
        self.assertIn("+0.46 to +1.54", explain(result, "kg", "session", smallest=0.5))

    def test_too_little_data(self):
        self.assertEqual(compare([1, 2, 3], [4, 5, 6, 7])["verdict"], "not enough data")

    def test_blocks_must_have_whole_weeks(self):
        import pandas as pd
        weeks = pd.Series([1.0, 2.0, 3.0], index=pd.to_datetime(["2026-11-30", "2026-12-07", "2026-12-14"]))
        picked = app["block_values"](weeks, pd.Timestamp("2026-11-30").date(), pd.Timestamp("2026-12-15").date(), True)
        self.assertEqual(list(picked), [1.0, 2.0])


if __name__ == "__main__":
    for title, effect in (("PLANTED EFFECT of +3 kg", 3), ("NO EFFECT", 0)):
        a, b = made_up_blocks(effect, seed=1)
        print(f"--- {title}")
        print("Block A:", " ".join(f"{v:.1f}" for v in a))
        print("Block B:", " ".join(f"{v:.1f}" for v in b))
        print(explain(compare(a, b), "kg", "session"))
        print(f"Over 2000 such datasets, called different {share_called_different(effect):.1%} of the time.")
    print("--- SMALL EFFECT of +1 kg")
    print(f"Over 2000 such datasets, found {share_called_different(1):.1%} of the time.")
