"""Tests for weekly running distance, using made-up runs you can add up by hand."""
import unittest

from tests.test_tcx import load_app_functions


def run(start_utc, metres, sport="running"):
    return {"start_time_utc": start_utc, "distance_m": metres, "sport": sport}


class WeeklyDistanceTest(unittest.TestCase):
    def test_adds_up_by_singapore_week(self):
        weekly = load_app_functions()["weekly_running_distance"]
        table = weekly([
            run("2026-11-30T10:00:00+00:00", 5000),
            run("2026-12-06T10:00:00+00:00", 3000),             # Sunday, same week: 8 km
            run("2026-12-06T22:00:00+00:00", 2000),             # Monday 6 am in Singapore
            run("2026-12-07T10:00:00+00:00", 9000, "walking"),  # not counted
            run("2026-12-22T10:00:00+00:00", 4000),             # one empty week before this
        ])
        self.assertEqual(table.values.tolist(), [
            ["2026-11-30", 8.0, 2],
            ["2026-12-07", 2.0, 1],
            ["2026-12-14", 0.0, 0],
            ["2026-12-21", 4.0, 1],
        ])


if __name__ == "__main__":
    unittest.main()
