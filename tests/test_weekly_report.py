"""Tests for the weekly report, using made-up runs, lifts and logs."""
import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

from tests.test_tcx import load_app_functions

app = load_app_functions()
WEEK = date(2026, 11, 30)  # a Monday


def run(day, km, hr=140.0):
    return {"run_id": day, "start_time_utc": f"{day}T01:00:00+00:00", "distance_m": km * 1000,
            "duration_sec": km * 400, "sport": "running", "avg_hr": hr}


def lift(day, exercise, kg, reps=5, kind="normal"):
    return {"exercise_title": exercise, "start_time": pd.Timestamp(day), "date": day,
            "weight_kg": kg, "reps": reps, "set_type": kind, "set_index": 0}


class WeeklyReportTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        old = os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, old)
        Path("data/ian").mkdir(parents=True)

    def report(self, runs=(), sets=(), unread=()):
        table = pd.DataFrame(list(sets)) if sets else None
        return app["weekly_report"](list(runs), table, list(unread), WEEK, lambda run_id: pd.DataFrame())

    def save(self, name, entries):
        Path("data/ian", name).write_text(json.dumps(entries), encoding="utf-8")

    def test_running_figures_against_the_four_weeks_before(self):
        runs = [run("2026-11-02", 8), run("2026-11-09", 6), run("2026-11-16", 4), run("2026-11-23", 2),
                run("2026-12-01", 4), run("2026-12-06", 2, hr=None), run("2026-12-07", 30)]
        text = self.report(runs)
        for expected in ("You ran 2 times, 6.0 km in total, in 40:00.",
                         "was 5.0 km (4 runs in those 4 weeks)",
                         "Your longest run was 4.0 km, 50% shorter than your best of the 4 weeks before (8.0 km).",
                         "| 1 Dec | 4.0 km | 26:40 | 6:40 | 140 |", "| 6 Dec | 2.0 km | 13:20 | 6:40 | — |",
                         "could not be measured on 1 Dec, 6 Dec"):
            self.assertIn(expected, text)
        self.assertNotIn("30.0 km", text)  # that run is after the week

    def test_lifting_figures_and_one_rep_max_groups(self):
        sets = [lift("2026-10-20", "Squat (Barbell)", 60), lift("2026-11-03", "Leg Extension (Machine)", 50),
                lift("2026-11-03", "Chest Fly (Machine)", 40), lift("2026-11-10", "Chest Fly (Machine)", 40),
                lift("2026-12-01", "Squat (Barbell)", 50), lift("2026-12-01", "Leg Extension (Machine)", 55),
                lift("2026-12-01", "Chest Fly (Machine)", 40), lift("2026-12-01", "Plank Twists", 10),
                lift("2026-12-01", "Squat (Barbell)", 200, kind="warmup")]
        text = self.report(sets=sets)
        for expected in ("You did 1 workout with 4 working sets.",
                         "was 0.5 workouts and 0.8 working sets",
                         "- Higher: Leg Extension (Machine) 64.2 kg (was 58.3).",
                         "- Lower: Squat (Barbell) 58.3 kg (was 70.0).",
                         "- Same: Chest Fly (Machine) 46.7 kg (was 46.7).",
                         "- Nothing to compare: Plank Twists 11.7 kg."):
            self.assertIn(expected, text)

    def test_says_so_instead_of_guessing_when_there_is_little_history(self):
        text = self.report([run("2026-11-30", 5)], [lift("2026-11-30", "Squat (Barbell)", 60)])
        self.assertEqual(text.count("not enough history"), 2)
        self.assertNotIn("longest run", text)

    def test_unreadable_strava_runs_are_mentioned(self):
        text = self.report(unread=["Dec 1, 2026, 1:47:25 PM · 1.5 km", "Nov 14, 2026, 9:41:38 AM · 2.5 km"])
        self.assertIn("1 Strava run from this week could not be read", text)
        self.assertIn("1 Strava run from the 4 weeks before could not be read", text)

    def test_logs_show_only_that_week_and_a_damaged_one_does_not_stop_it(self):
        self.save("morning_log.json", [{"date": "2026-12-02", "soreness": 3, "hours_slept": 6.5, "tiredness": 7},
                                       {"date": "2026-12-08", "soreness": 9, "hours_slept": 1, "tiredness": 9}])
        self.save("experiments.json", [{"question": "Does it help?", "change": "slow lowering", "measure": "reps",
                                        "weeks": 2, "smallest_difference": "3 reps", "started": "2026-11-24"}])
        Path("data/ian/pain_log.json").write_text("not json", encoding="utf-8")
        text = self.report()
        for expected in ("soreness 3/10, slept 6.5 h", "Does it help? Changing: slow lowering.",
                         "Rehab exercises: nothing recorded on this computer.", "Pain after running: could not be read."):
            self.assertIn(expected, text)
        self.assertNotIn("soreness 9/10", text)


def screen():
    import pandas as pd
    from tests.test_tcx import load_app_functions

    app = load_app_functions()
    monday = pd.Timestamp.now(tz="UTC").normalize()
    monday -= pd.Timedelta(days=monday.weekday())
    runs = [{"run_id": str(w), "start_time_utc": (monday - pd.Timedelta(weeks=w, hours=-30)).isoformat(),
             "distance_m": 5000.0 + w, "duration_sec": 1800.0, "sport": "running", "avg_hr": 140.0}
            for w in range(0, 7)]
    app["render_report"]([], runs, None)


class WeeklyReportScreenTest(unittest.TestCase):
    def test_offers_finished_weeks_only_newest_first(self):
        at = AppTest.from_function(screen, default_timeout=120).run()
        self.assertFalse(at.exception)
        self.assertEqual(len(at.selectbox[0].options), 6)  # the current week is not finished
        self.assertTrue(any("You ran once" in m.value for m in at.markdown))


if __name__ == "__main__":
    unittest.main()
