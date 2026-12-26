"""Treadmill and outdoor pieces of one run are counted together (made-up runs only)."""
import copy
import unittest
from datetime import date

import pandas as pd

from tests.test_tcx import load_app_functions


def piece(start, minutes, km, indoor, hr=150, sport="running"):
    return {"run_id": start, "start_time_utc": f"2026-12-26T{start}:00+00:00", "duration_sec": minutes * 60,
            "distance_m": km * 1000, "is_indoor": indoor, "avg_hr": hr, "max_hr": hr and hr + 10, "sport": sport,
            "run_date": "2026-12-26", "file_name": f"{start}.fit"}


# out for 6 min, a 14 min break, 40 min on the treadmill, a 1 min break, 6 min outdoors
MIXED = [piece("10:00", 6, 1.0, False, 140), piece("10:20", 40, 7.0, True, 150), piece("11:01", 6, 1.0, False, 160)]


class GroupRunsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app_functions()

    def group(self, *runs):
        return self.app["group_mixed_runs"](list(runs))

    def test_the_pieces_become_one_run_without_changing_them(self):
        before = copy.deepcopy(MIXED)
        [run] = self.group(*reversed(MIXED))
        self.assertEqual(run["distance_m"], 9000)
        self.assertEqual(run["duration_sec"], 52 * 60)  # breaks left out
        self.assertAlmostEqual(run["avg_hr"], 150)      # (6 x 140 + 40 x 150 + 6 x 160) / 52
        self.assertEqual(run["start_time_utc"], MIXED[0]["start_time_utc"])
        self.assertEqual(run["max_hr"], 170)
        self.assertEqual(self.app["run_label"](run), "2026-12-26 Indoor + outdoor 9.00 km · 52:00")
        self.assertEqual(run["run_id"], "10:20")        # the longest piece
        self.assertEqual(run["parts"], MIXED)
        self.assertEqual(MIXED, before)

    def test_what_stays_separate(self):
        first = piece("10:00", 10, 2, False)
        for name, other in (("21 minute break", piece("10:31", 10, 2, True)),
                            ("both outdoors", piece("10:12", 10, 2, False)),
                            ("a walk", piece("10:12", 10, 1, True, sport="walking")),
                            ("two recordings at once", piece("10:03", 10, 2, True))):
            with self.subTest(name):
                self.assertEqual(self.group(first, other), [first, other])
        self.assertEqual(len(self.group(first, piece("10:30", 10, 2, True))), 1)  # exactly 20 minutes

    def test_missing_heart_rate_is_left_out_of_the_average(self):
        a, b = piece("10:00", 10, 2, False, None), piece("10:12", 10, 2, True, 150)
        self.assertEqual(self.group(a, b)[0]["avg_hr"], 150)
        b["avg_hr"] = float("nan")
        self.assertIsNone(self.group(a, b)[0]["avg_hr"])

    def test_the_long_run_shows_its_full_distance(self):
        runs = self.group(*MIXED)
        self.assertEqual(list(self.app["long_run_progress"](runs)["km"]), [9.0])
        self.assertEqual(list(self.app["weekly_running_distance"](runs)["km"]), [9.0])
        self.assertIn("9.0 km", self.app["plan_pointers"](runs, pd.Timestamp("2026-12-26"))[0])
        self.assertIn("Already logged today: 9.0 km", self.app["todays_run_html"](date(2026, 12, 26), runs))


if __name__ == "__main__":
    unittest.main()
