"""Tests for the training, rehab and experiment section of the coach prompt, using made-up records."""
import json
import os
import sqlite3
import tempfile
import unittest
from datetime import date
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

    def test_every_log_and_experiment_is_included(self):
        self.save("pain_log.json", [{"date": "2026-12-01", "pain": 4, "where": "left shin", "start_km": 3.5,
                                     "shoes": "Blue pair", "gone_next_morning": False},
                                    {"date": "2026-01-01", "pain": 9, "where": "old injury", "start_km": None,
                                     "shoes": "", "gone_next_morning": None}])
        self.save("morning_log.json", [{"date": "2026-12-02", "soreness": 3, "hours_slept": 6.5, "tiredness": 7}])
        self.save("rehab_log.json", [{"date": "2026-12-03", "exercise": "Calf raises", "sets": 3, "reps": 12,
                                      "weight_kg": None, "notes": "felt\nstiff"}])
        self.save("experiments.json", [{"question": "Does it help?", "change": "slow lowering", "measure": "reps",
                                        "weeks": 2, "smallest_difference": "3 reps", "started": "2026-12-01"}])
        text = self.text()
        for expected in ("pain 4/10, left shin, from km 3.5, still there next morning, shoes: Blue pair",
                         "soreness 3/10, slept 6.5 h, tiredness 7/10", "Calf raises 3×12 (body weight), note: felt stiff", "Tibialis raises (none logged)",
                         "[running, 2026-12-01 to 2026-12-14] Question: Does it help?"):
            self.assertIn(expected, text)
        self.assertNotIn("old injury", text)  # older than 8 weeks

    def test_lifting_sessions_are_included_without_warmups(self):
        Path("my-data").mkdir()
        rows = ["title,start_time,exercise_title,set_index,set_type,weight_kg,reps,distance_km,duration_seconds,rpe",
                'Legs,"8 Dec 2026, 18:00",Squat (Barbell),0,warmup,20,10,,,',
                'Legs,"8 Dec 2026, 18:00",Squat (Barbell),1,normal,60,5,,,8',
                'Legs,"8 Dec 2026, 18:00",Plank,0,normal,,,,45,']
        Path("my-data/Hevy test.csv").write_text("\n".join(rows), encoding="utf-8")
        text = self.text()
        self.assertIn("2026-12-08 Legs: Squat (Barbell): 60 kg×5 @RPE 8; Plank: 45 s", text)
        self.assertNotIn("20 kg", text)
        self.assertIn("Squat (Barbell): 70 kg (not done)", text)

    def test_lifting_from_the_database_with_blank_columns_and_notes(self):
        sets = pd.DataFrame([{"title": "Legs", "start_time": "2026-12-08T18:00:00", "date": "2026-12-08",
                              "exercise_title": "Calf Press (Machine)", "set_index": 0, "set_type": "normal",
                              "weight_kg": 40.0, "reps": 12.0, "distance_km": None, "duration_seconds": None,
                              "rpe": None, "description": None, "exercise_notes": "left side tight"}])
        db = sqlite3.connect("my-data.db")
        sets.to_sql("lifting_sets", db, index=False)
        db.close()
        self.assertIn("Calf Press (Machine): 40 kg×12 (note: left side tight)", self.text())

    def test_each_run_has_its_date_and_empty_weeks_are_shown(self):
        db = sqlite3.connect("my-data.db")
        pd.DataFrame([{"run_id": "r1", "start_time_utc": "2026-12-01T01:00:00+00:00", "distance_m": 5000.0,
                       "duration_sec": 1800.0, "sport": "running", "avg_hr": 150.0, "file_name": "a.fit"}]
                     ).to_sql("runs", db, index=False)
        pd.DataFrame(columns=["run_id", "time", "cadence_spm", "speed_ms"]).to_sql("trackpoints", db, index=False)
        db.close()
        text = self.text()
        for expected in ("Newest run uploaded: 2026-12-01", "2026-12-01: 5.0 km, 30:00, 150 bpm",
                         "Week of 2026-11-30: 5.0 km in 1 run(s)", "Week of 2026-12-07 (not over yet): no run recorded"):
            self.assertIn(expected, text)

    def test_lifting_weeks_are_whole_and_comparisons_honest(self):
        Path("my-data").mkdir()
        rows = ["title,start_time,exercise_title,set_index,set_type,weight_kg,reps,distance_km,duration_seconds,rpe",
                'Legs,"6 Oct 2026, 18:00",Calf Press (Machine),0,normal,40,15,,,',
                'Legs,"16 Nov 2026, 07:00",Calf Press (Machine),0,normal,40,12,,,',
                'Carry,"16 Nov 2026, 07:30",Farmers Walk,0,normal,32,,0.04,,']
        Path("my-data/Hevy test.csv").write_text("\n".join(rows), encoding="utf-8")
        text = self.text()
        for expected in ("Calf Press (Machine): 56 kg (no comparable set)", "Farmers Walk: 32 kg 40 m",
                         "Week of 2026-11-16: ", "Week of 2026-11-23: no workout recorded",
                         "Newest workout uploaded: 2026-11-16"):
            self.assertIn(expected, text)

    def test_physio_exercises_are_named_even_if_not_done(self):
        self.assertIn("Tibialis raises (none logged)", self.text())

    def test_says_so_when_there_is_nothing_or_a_file_is_damaged(self):
        Path("data/ian/pain_log.json").write_text("not json", encoding="utf-8")
        text = self.text()
        self.assertIn("### After-run pain log\n  - Could not be read", text)
        self.assertIn("### Morning check\n  - Nothing recorded.", text)


if __name__ == "__main__":
    unittest.main()
