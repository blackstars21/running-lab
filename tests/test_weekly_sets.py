"""Tests for weekly sets per muscle, using made-up sets you can count by hand."""
import unittest

import pandas as pd

from tests.test_tcx import load_app_functions


class WeeklySetsTest(unittest.TestCase):
    def test_counts_by_week_and_muscle(self):
        count = load_app_functions()["weekly_sets_per_muscle"]
        sets = pd.DataFrame([
            ("2026-11-30", "Squat (Barbell)", "warmup"),   # Monday; warm-up, not counted
            ("2026-11-30", "Squat (Barbell)", "normal"),
            ("2026-12-06", "Squat (Barbell)", "normal"),   # Sunday, same week
            ("2026-12-06", "Running", "normal"),           # conditioning, not counted
            ("2026-12-07", "Squat (Barbell)", "normal"),   # next Monday, new week
            ("2026-12-07", "Made Up Move", "dropset"),
        ], columns=["date", "exercise_title", "set_type"])

        self.assertEqual(count(sets).values.tolist(), [
            ["2026-11-30", "Glutes", 1.0],     # squats help glutes: 2 x half
            ["2026-11-30", "Quads", 2.0],
            ["2026-12-07", "Glutes", 0.5],
            ["2026-12-07", "Quads", 1.0],
            ["2026-12-07", "Unmapped", 1.0],
        ])


if __name__ == "__main__":
    unittest.main()
