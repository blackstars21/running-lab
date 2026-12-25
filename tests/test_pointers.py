"""Tests for the pain, sleep and plan pointers and the saved pointer history (made-up data only)."""
import unittest
from datetime import date, timedelta

import pandas as pd

from tests.test_tcx import load_app_functions

app = load_app_functions()
TODAY = pd.Timestamp("2026-12-16")


def run(day: str, km: float) -> dict:
    return {"start_time_utc": f"{day}T01:00:00+00:00", "distance_m": km * 1000, "sport": "running"}


class PointerTest(unittest.TestCase):
    def test_not_enough_data_is_said_plainly(self):
        out = app["recovery_pointers"]([run("2026-12-15", 5)], [], [], TODAY)
        text = "\n".join(out)
        self.assertIn("nothing logged yet", text)
        self.assertIn("not enough data yet (0 of 8", text)
        self.assertIn("not enough data yet (0 of 3", text)

    def test_pain_still_there_next_morning_is_flagged(self):
        pain = [{"date": "2026-12-14", "pain": 3, "where": "calf", "gone_next_morning": False}]
        text = "\n".join(app["recovery_pointers"]([], pain, [], TODAY))
        self.assertIn("still there next morning", text)

    def test_pain_follows_distance_over_ten_weeks(self):
        runs, pain = [], []
        for i in range(10):
            monday = date(2026, 9, 28) + timedelta(weeks=i)
            km = 10 if i % 2 else 30
            runs.append(run(monday.isoformat(), km))
            pain.append({"date": monday.isoformat(), "pain": 5 if km == 30 else 1, "where": "x",
                         "gone_next_morning": True})
        text = "\n".join(app["recovery_pointers"](runs, pain, [], TODAY))
        self.assertIn("higher in longer weeks", text)

    def test_a_gap_that_chance_explains_is_not_called_a_pattern(self):
        runs, pain = [], []
        for i, score in enumerate([5, 1, 0, 1, 6, 4, 1, 1]):  # longer weeks 5, 0, 6, 1; shorter weeks 1, 1, 4, 1
            monday = date(2026, 10, 5) + timedelta(weeks=i)
            runs.append(run(monday.isoformat(), 10 if i % 2 else 30))
            pain.append({"date": monday.isoformat(), "pain": score, "where": "x", "gone_next_morning": True})
        self.assertIn("no clear link", "\n".join(app["recovery_pointers"](runs, pain, [], TODAY)))

    def test_advice_does_not_contradict_the_race_plan(self):
        runs = [run(f"2027-{d}", km) for d, km in (("02-07", 11), ("02-14", 12), ("02-21", 13), ("03-06", 17), ("03-13", 12))]
        text = "\n".join(app["next_steps"](runs, None, [], pd.Timestamp("2027-03-16")))
        self.assertIn("shorter than your recent best", text)
        self.assertNotIn("build back", text)
        self.assertIn("race on Sun 21 Mar", app["plan_pointers"](runs, pd.Timestamp("2027-03-16"))[0])

    def test_old_data_is_said_where_it_is_seen(self):
        out = app["next_steps"]([run("2026-10-01", 5), run("2026-11-01", 5)], None, [], TODAY)
        line = next(ln for ln in out if "newest data" in ln)
        self.assertFalse(app["_is_waiting"](line))

    def test_short_sleep_is_noticed(self):
        morning = [{"date": f"2026-12-{d}", "hours_slept": 5.5, "tiredness": 7, "soreness": 2} for d in (13, 14, 15)]
        text = "\n".join(app["recovery_pointers"]([], [], morning, TODAY))
        self.assertIn("averaged 5.5 h", text)
        self.assertIn("favour easy", text)

    def test_review_waits_a_week_then_compares_distance(self):
        entry = {"date": "2026-12-01", "pointers": ["x"]}
        runs = [run("2026-11-29", 10), run("2026-12-03", 20)]
        self.assertEqual(app["pointer_review"](entry, runs, pd.Timestamp("2026-12-05")), "Too soon to review.")
        self.assertIn("10.0 km in the 7 days up to then, 20.0 km", app["pointer_review"](entry, runs, TODAY))

    def test_plan_pointer_names_the_long_run(self):
        out = app["plan_pointers"]([run("2026-12-15", 8)], TODAY)
        self.assertIn("Plan week 1", out[0])
        self.assertIn("8.0 km", out[0])
        self.assertEqual(app["plan_pointers"]([], pd.Timestamp("2026-12-01")), [])


if __name__ == "__main__":
    unittest.main()
