"""Tests for experiment cards, using made-up cards."""
import importlib.util
import unittest
from datetime import date
from pathlib import Path

PAGE = Path(__file__).resolve().parent.parent / "log_tabs" / "experiments.py"
spec = importlib.util.spec_from_file_location("experiments", PAGE)
exp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exp)


class ExperimentTest(unittest.TestCase):
    def card(self):
        return exp.make_card("Does it help?", "slow lowering", "reps", 2, "3 reps")

    def test_every_field_is_required(self):
        for fields in (("", "c", "m", 2, "s"), ("q", " ", "m", 2, "s"), ("q", "c", "", 2, "s"),
                       ("q", "c", "m", None, "s"), ("q", "c", "m", 2, "")):
            with self.assertRaises(ValueError):
                exp.make_card(*fields)

    def test_only_a_saved_card_can_start_and_only_once(self):
        card = self.card()
        with self.assertRaises(ValueError):
            exp.start_card([], card["id"], date(2026, 12, 1))
        started = exp.start_card([card], card["id"], date(2026, 12, 1))
        self.assertEqual(started[0]["started"], "2026-12-01")
        with self.assertRaises(ValueError):
            exp.start_card(started, card["id"], date(2026, 12, 5))

    def test_counts_down_to_the_last_day(self):
        card = {**self.card(), "started": "2026-12-01"}          # 2 weeks: 1 to 14 December
        self.assertEqual(exp.end_date(card), date(2026, 12, 14))
        self.assertIn("1 day(s) left", exp.status(card, date(2026, 12, 14)))
        self.assertIn("Finished", exp.status(card, date(2026, 12, 15)))


if __name__ == "__main__":
    unittest.main()
