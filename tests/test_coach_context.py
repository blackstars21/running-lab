"""Tests for the facts beyond the picked run in the coach prompt, using made-up records."""
import json
import os
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from tests.test_tcx import load_app_functions

app = load_app_functions()
TODAY = date(2026, 12, 11)


class CoachContextTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        old = os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, old)
        Path("data/ian").mkdir(parents=True)

    def save(self, name, entries):
        Path("data/ian", name).write_text(json.dumps(entries), encoding="utf-8")

    def text(self):
        return "\n".join(app["coach_context"](TODAY))

    def add_runs(self, *runs):
        """(date, km) pairs, one hour each."""
        db = sqlite3.connect("my-data.db")
        pd.DataFrame([{"run_id": f"r{i}", "start_time_utc": f"{day}T01:00:00+00:00", "distance_m": km * 1000.0,
                       "duration_sec": 3600.0, "sport": "running", "avg_hr": 150.0, "file_name": "a.fit"}
                      for i, (day, km) in enumerate(runs)]).to_sql("runs", db, index=False)
        db.close()

    def plan(self, today):
        return "\n".join(app["coach_plan"](today))

    def pain(self, *entries):
        self.save("pain_log.json", [{"date": d, "pain": p, "where": "right Achilles" if p else "", "start_km": None,
                                     "shoes": "", "gone_next_morning": gone} for d, p, gone in entries])
        return app["coach_pain_limit"](TODAY)

    def test_logs_and_the_running_experiment_are_summed_up(self):
        self.save("pain_log.json", [{"date": "2026-12-01", "pain": 4, "where": "left shin", "start_km": 3.5,
                                     "shoes": "Blue pair", "gone_next_morning": False},
                                    {"date": "2026-01-01", "pain": 9, "where": "old injury", "start_km": None,
                                     "shoes": "", "gone_next_morning": None}])
        self.save("morning_log.json", [{"date": f"2026-12-{d:02d}", "soreness": 3, "hours_slept": 6.5, "tiredness": 7}
                                       for d in range(1, 12)])
        self.save("rehab_log.json", [{"date": d, "exercise": "Calf raises", "sets": 3, "reps": 12,
                                      "weight_kg": None, "notes": "felt\nstiff"} for d in ("2026-12-03", "2026-12-05")])
        card = {"measure": "reps", "weeks": 2, "smallest_difference": "3 reps"}
        self.save("experiments.json", [{**card, "question": "Does it help?", "change": "slow lowering", "started": "2026-12-01"},
                                       {**card, "question": "Old one?", "change": "x", "started": "2026-01-01"},
                                       {**card, "question": "Later?", "change": "y", "started": None}])
        text = self.text()
        for expected in ("pain 4/10, left shin, from km 3.5, still there next morning",
                         "Today: soreness 3/10, slept 6.5 h, tiredness 7/10", "Average of 7 mornings",
                         "Calf raises: on 2 day(s), newest 2026-12-05 3×12 (body weight), note: felt stiff",
                         "Tibialis raises: none logged", "Does it help? Changing: slow lowering. Until 2026-12-14."):
            self.assertIn(expected, text)
        for left_out in ("old injury", "Old one?", "Later?", "2026-12-02: soreness"):
            self.assertNotIn(left_out, text)

    def test_pain_limit(self):
        self.assertTrue(self.pain().startswith("unknown"))
        self.assertTrue(self.pain(("2026-12-10", 6, None)).startswith("REST"))
        self.assertTrue(self.pain(("2026-12-10", 4, False)).startswith("REST"))
        self.assertTrue(self.pain(("2026-12-10", 4, True)).startswith("EASY ONLY"))
        self.assertTrue(self.pain(("2026-12-10", 2, False)).startswith("EASY ONLY"))
        self.assertTrue(self.pain(("2026-12-08", 7, False), ("2026-12-10", 0, None)).startswith("EASY ONLY"))
        self.assertTrue(self.pain(("2026-12-10", 2, True)).startswith("OK"))
        # an old entry says nothing certain about today
        self.assertTrue(self.pain(("2026-11-20", 1, True)).startswith("unknown"))
        self.assertTrue(self.pain(("2026-11-20", 7, False)).startswith("EASY ONLY"))

    def test_a_damaged_pain_log_never_reads_as_fine(self):
        Path("data/ian/pain_log.json").write_text("not json", encoding="utf-8")
        text = self.text()
        self.assertIn("## Pain after runs, last 3 weeks\n  - Could not be read", text)
        self.assertIn("My pain limit: unknown, the pain log could not be read", text)

    def test_missing_records_are_named(self):
        text = self.text()
        self.assertIn("Not recorded: Running; Lifting, last 10 days; Rehab", text)
        self.assertIn("My pain limit: unknown", text)

    def test_older_rehab_is_not_called_unrecorded(self):
        self.save("rehab_log.json", [{"date": "2026-11-20", "exercise": "Calf raises", "sets": 3, "reps": 12,
                                      "weight_kg": None, "notes": ""}])
        text = self.text()
        self.assertIn("None logged in the last 2 weeks. Newest: 2026-11-20.", text)
        self.assertNotIn("; Rehab", text)

    def test_next_runs_have_day_length_pace_and_heart_rate(self):
        text = self.plan(date(2027, 1, 11))  # Monday of week 5
        self.assertIn("1. Tue 12 Jan: Threshold, 5 × 1 km, about 51 min in all. Pace 5:36 /km (10.7 km/h for each rep). "
                      "Heart rate up to 178 bpm.", text)
        self.assertIn("2. Thu 14 Jan: Easy Z2, 30 min.", text)
        self.assertIn("3. Sat 16 Jan: Long run, 9 km, about 64 min in all.", text)
        self.assertIn("Sunday is fine too.", text)
        self.assertNotIn("4. ", text)

    def test_runs_already_done_are_not_offered_again(self):
        self.add_runs(("2027-01-12", 8.0), ("2027-01-16", 9.0))
        tuesday = self.plan(date(2027, 1, 12))
        self.assertIn("Already ran 8.0 km today", tuesday)
        self.assertIn("1. Thu 14 Jan", tuesday)
        sunday = self.plan(date(2027, 1, 17))  # Saturday's run was the long run
        self.assertIn("1. Tue 19 Jan", sunday)
        self.assertIn("Planned Tue 12 Jan: Threshold, 5 × 1 km. Ran 8.0 km.", sunday)
        self.assertIn("Planned Thu 14 Jan: Easy Z2, 30 min. No run recorded.", sunday)

    def test_plan_works_on_every_day_and_the_race_is_the_last_run(self):
        self.add_runs(("2027-03-14", 11.2))
        day = date(2026, 12, 7)
        while day <= date(2027, 3, 25):
            self.assertTrue(self.plan(day))
            day += timedelta(days=1)
        self.assertIn("2. Sun 21 Mar: 2XU Half Marathon", self.plan(date(2027, 3, 17)))
        self.assertIn("My longest run in the last 8 weeks was 11.2 km", self.plan(date(2027, 3, 17)))
        self.assertIn("1. Sun 21 Mar", self.plan(date(2027, 3, 20)))
        self.assertIn("is over", self.plan(date(2027, 3, 22)))

    def test_lifting_shows_exercises_and_sets_without_warmups(self):
        Path("my-data").mkdir()
        rows = ["title,start_time,exercise_title,set_index,set_type,weight_kg,reps,distance_km,duration_seconds,rpe",
                'Old,"16 Nov 2026, 18:00",Deadlift (Barbell),0,normal,90,5,,,8',
                'Legs,"8 Dec 2026, 18:00",Squat (Barbell),0,warmup,20,10,,,',
                'Legs,"8 Dec 2026, 18:00",Squat (Barbell),1,normal,60,5,,,8',
                'Legs,"8 Dec 2026, 18:00",Plank,0,normal,,,,45,']
        Path("my-data/Hevy test.csv").write_text("\n".join(rows), encoding="utf-8")
        text = self.text()
        self.assertIn("2026-12-08 Legs: Squat (Barbell) 1 set(s), Plank 1 set(s)", text)
        self.assertNotIn("Deadlift", text)

    def test_lifting_from_the_database_keeps_notes(self):
        sets = pd.DataFrame([{"title": "Legs", "start_time": "2026-12-08T18:00:00", "date": "2026-12-08",
                              "exercise_title": "Calf Press (Machine)", "set_index": 0, "set_type": "normal",
                              "weight_kg": 40.0, "reps": 12.0, "distance_km": None, "duration_seconds": None,
                              "rpe": None, "description": None, "exercise_notes": "left side tight"}])
        db = sqlite3.connect("my-data.db")
        sets.to_sql("lifting_sets", db, index=False)
        db.close()
        self.assertIn("Calf Press (Machine) 1 set(s) (note: left side tight)", self.text())

    def test_weeks_and_recent_runs(self):
        self.add_runs(("2026-11-24", 7.0), ("2026-12-01", 5.0))
        text = self.text()
        for expected in ("Last run recorded: 2026-12-01, 10 day(s) ago", "2026-12-01: 5.0 km, 1:00:00, 150 bpm",
                         "30 Nov: 5.0 km, 1 run(s), longest 5.0", "07 Dec (not over): no run recorded",
                         "23 Nov: 7.0 km"):
            self.assertIn(expected, text)
        self.assertNotIn("2026-11-24:", text)  # single runs only for the last 2 weeks


if __name__ == "__main__":
    unittest.main()
