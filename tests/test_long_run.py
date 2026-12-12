"""Tests for long run progress, using made-up runs you can check by hand."""
import unittest

import pandas as pd

from tests.test_tcx import load_app_functions


def run(day, km, minutes):
    return {"start_time_utc": f"{day}T10:00:00+00:00", "distance_m": km * 1000,
            "duration_sec": minutes * 60, "sport": "running"}


class LongRunTest(unittest.TestCase):
    def test_longest_run_per_week_and_change(self):
        progress = load_app_functions()["long_run_progress"]
        table = progress([
            run("2026-11-30", 5.0, 35), run("2026-12-02", 3.0, 20),  # longest: 5 km
            run("2026-12-08", 6.0, 42),                              # 6 vs 5 = +20%
            run("2026-12-22", 6.6, 46),                              # empty week, then 6.6 vs 6 = +10%
        ])
        self.assertEqual(list(table["week_start"]), ["2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21"])
        self.assertEqual(list(table["km"]), [5.0, 6.0, 0.0, 6.6])
        self.assertEqual(list(table["minutes"]), [35, 42, 0, 46])
        change = table["change_pct"]
        self.assertTrue(pd.isna(change[0]) and pd.isna(change[2]))
        self.assertAlmostEqual(change[1], 20.0)
        self.assertAlmostEqual(change[3], 10.0)


if __name__ == "__main__":
    unittest.main()
