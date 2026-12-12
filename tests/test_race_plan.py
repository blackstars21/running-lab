"""The race tab: week lookup, plan shape and that the tab draws without errors (made-up data only)."""
import unittest
from datetime import date

from test_tcx import load_app_functions


class RacePlanTest(unittest.TestCase):
    def setUp(self):
        self.app = load_app_functions()

    def test_fourteen_weeks_ending_on_race_day(self):
        a = self.app
        self.assertEqual(len(a["RACE_WEEKS"]), 14)
        last_monday = date.fromordinal(a["PLAN_START"].toordinal() + 13 * 7)
        self.assertEqual((a["RACE_DATE"] - last_monday).days, 6)
        self.assertEqual(a["RACE_DATE"].weekday(), 6)  # a Sunday

    def test_week_lookup(self):
        f = self.app["race_week_index"]
        self.assertEqual(f(date(2026, 12, 12)), 0)   # before the plan: shows week 1 as next
        self.assertEqual(f(date(2026, 12, 14)), 0)
        self.assertEqual(f(date(2026, 12, 20)), 0)
        self.assertEqual(f(date(2026, 12, 21)), 1)
        self.assertEqual(f(date(2027, 3, 21)), 13)   # race day
        self.assertIsNone(f(date(2027, 3, 22)))

    def test_week_one_threshold_is_already_done(self):
        self.assertEqual(self.app["RACE_WEEKS"][0][0], self.app["RACE_DONE"])
        self.assertEqual(self.app["RACE_WEEKS"][1][0], "4 × 1 km")

    def test_calibration_replaces_the_threshold_run_in_weeks_4_8_and_13(self):
        w, cal = self.app["RACE_WEEKS"], self.app["RACE_CAL"]
        self.assertEqual([i + 1 for i, x in enumerate(w) if x[0] == cal], [4, 8, 13])

    def test_matches_the_written_plan(self):
        w = self.app["RACE_WEEKS"]
        self.assertEqual(w[9][:3], ("5 × 1 km", "40 min", "13.5 km, last 5 @ 7:00"))
        self.assertEqual(w[11][2], "17 km, last 8 @ 7:00")
        self.assertEqual([i + 1 for i, x in enumerate(w) if x[4] == "Easier week"], [4, 8])


if __name__ == "__main__":
    unittest.main()
