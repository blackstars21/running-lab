"""Tests for the Today card sentences, using made-up data."""
import unittest
from datetime import date

from nav import today_lines


def run(day, km=8.0, mins=50, hr=150.0, indoor=False):
    return {"run_date": day, "start_time_utc": day + "T00:00:00+00:00", "distance_m": km * 1000,
            "duration_sec": mins * 60, "avg_hr": hr, "is_indoor": indoor, "sport": "running"}


class TodayTest(unittest.TestCase):
    def test_empty_app_points_to_upload_and_morning_check(self):
        lines = today_lines(date(2026, 12, 13), [], [])
        self.assertIn("not logged", lines[0][1])
        self.assertEqual(lines[0][2], "Morning")
        self.assertIn("No runs yet", lines[1][1])

    def test_done_check_and_last_run(self):
        morning = [{"date": "2026-12-13", "soreness": 2, "hours_slept": 7.5, "tiredness": 3}]
        lines = today_lines(date(2026, 12, 13), [run("2026-12-10"), run("2026-12-12", indoor=True)], morning)
        self.assertIn("done", lines[0][1])
        self.assertIsNone(lines[0][2])
        self.assertIn("yesterday", lines[1][1])
        self.assertIn("treadmill", lines[1][1])

    def test_walks_are_not_runs(self):
        walk = run("2026-12-12") | {"sport": "walking"}
        self.assertIn("No runs yet", today_lines(date(2026, 12, 13), [walk], [])[1][1])


if __name__ == "__main__":
    unittest.main()
