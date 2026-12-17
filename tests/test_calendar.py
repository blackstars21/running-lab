"""Tests for the dashboard calendar, using made-up runs and sets."""
import unittest
from datetime import date

import pandas as pd

from tests.test_tcx import load_app_functions


class CalendarTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app_functions()

    def test_marks_run_and_gym_days_in_singapore_time(self):
        runs = [
            {"start_time_utc": "2026-12-02T22:30:00Z", "distance_m": 5000, "sport": "running"},  # 6:30am 3 Dec SG
            {"start_time_utc": "2026-12-03T10:00:00Z", "distance_m": 3000, "sport": "running"},  # same day, adds up
            {"start_time_utc": "2026-12-05T01:00:00Z", "distance_m": 4000, "sport": "walking"},  # walks don't count
        ]
        sets = pd.DataFrame({"date": ["2026-12-03", "2026-12-04", "2026-12-06"],
                             "exercise_title": ["Squat (Barbell)", "Bench Press (Barbell)", "Running"]})
        days = self.app["activity_days"](runs, sets)
        self.assertEqual(sorted(days), ["2026-12-03", "2026-12-04"])
        self.assertEqual(days["2026-12-03"], {"run_km": 8.0, "gym": True})
        self.assertEqual(days["2026-12-04"], {"run_km": None, "gym": True})

    def test_no_lifting_data(self):
        days = self.app["activity_days"]([], None)
        self.assertEqual(days, {})

    def test_month_starts_on_monday(self):
        weeks = self.app["month_weeks"](2026, 12)  # 1 Dec 2026 is a Tuesday
        self.assertTrue(all(len(w) == 7 for w in weeks))
        self.assertEqual(weeks[0][:2], [None, date(2026, 12, 1)])
        self.assertEqual(sum(d is not None for w in weeks for d in w), 31)
        self.assertEqual(self.app["_shift_month"]((2026, 12), 1), (2027, 1))
        self.assertEqual(self.app["_shift_month"]((2027, 1), -1), (2026, 12))


if __name__ == "__main__":
    unittest.main()
