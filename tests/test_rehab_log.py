"""Tests for the rehab log, using made-up entries."""
import importlib.util
import unittest
from datetime import date
from pathlib import Path

PAGE = Path(__file__).resolve().parent.parent / "log_tabs" / "rehab.py"
spec = importlib.util.spec_from_file_location("rehab_log", PAGE)
rehab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rehab)


class RehabLogTest(unittest.TestCase):
    def test_entry_keeps_what_was_typed(self):
        entry = rehab.make_entry(date(2026, 12, 1), "  Calf   raise ", 3, 12, None, " left side ")
        self.assertEqual((entry["exercise"], entry["sets"], entry["reps"], entry["weight_kg"], entry["notes"]),
                         ("Calf raise", 3, 12, None, "left side"))

    def test_needs_a_name_sets_and_reps(self):
        for name, sets, reps in (("", 3, 10), ("Squat", None, 10), ("Squat", 3, 0)):
            with self.assertRaises(ValueError):
                rehab.make_entry(date(2026, 12, 1), name, sets, reps, None, "")

    def test_past_exercises_most_recent_first_without_repeats(self):
        names = rehab.known_exercises([{"exercise": n} for n in ("Calf raise", "Bridge", "Calf raise")])
        self.assertEqual(names, ["Calf raise", "Bridge"])

    def test_menu_has_physio_exercises_first_then_others_once(self):
        choices = rehab.exercise_choices([{"exercise": "Bridge"}, {"exercise": "Calf raises"}])
        self.assertEqual(choices, [*rehab.PHYSIO_EXERCISES, "Bridge"])

    def test_saving_does_not_reorder_the_menu(self):
        before = [{"exercise": "Aaa"}, {"exercise": "Zzz"}]
        self.assertEqual(rehab.exercise_choices(before), rehab.exercise_choices([*before, {"exercise": "Aaa"}]))


if __name__ == "__main__":
    unittest.main()
