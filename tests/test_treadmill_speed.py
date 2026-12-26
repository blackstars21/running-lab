"""A treadmill speed typed in Coach is saved with the run and used in its totals (made-up runs only)."""
import json
import os
import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

from log_tabs.pain import load_runs
from tests.test_tcx import APP, load_app_functions

META = Path("data/ian/runs_meta.json")


def run(rid, start, minutes, km, indoor):
    return {"run_id": rid, "file_hash": rid, "file_name": f"{rid}.fit", "start_time_utc": f"{start}:00+00:00",
            "run_date": start[:10], "duration_sec": minutes * 60.0, "distance_m": km * 1000.0, "is_indoor": indoor,
            "avg_hr": 150.0, "max_hr": 160, "sport": "running"}


class TreadmillSpeedTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        old = os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, old)
        # Newest first in the picker: "later" is the newest, and the mixed run is an older one.
        self.runs = [run("out", "2026-12-20T10:00", 6, 1.0, False), run("belt", "2026-12-20T10:10", 40, 7.0, True),
                     run("later", "2026-12-22T10:00", 30, 5.0, True)]
        (META.parent / "runs").mkdir(parents=True)
        META.write_text(json.dumps(self.runs), encoding="utf-8")
        for m in self.runs:
            n = int(m["duration_sec"]) + 1
            v = m["distance_m"] / m["duration_sec"]
            pd.DataFrame({"run_id": m["run_id"], "file_name": m["file_name"], "run_date": m["run_date"],
                          "time": pd.date_range(m["start_time_utc"], periods=n, freq="s"),
                          "elapsed_sec": [float(i) for i in range(n)], "distance_m": [i * v for i in range(n)],
                          "altitude_m": float("nan"), "hr": 150.0, "speed_ms": v, "cadence_spm": 168.0, "watts": 0.0,
                          "lat": float("nan") if m["is_indoor"] else 1.3, "lon": float("nan") if m["is_indoor"] else 103.8,
                          }).to_parquet(META.parent / "runs" / f"{m['run_id']}.parquet")

    def test_typed_speed_reaches_the_totals_and_zero_undoes_it(self):
        at = AppTest.from_file(str(APP), default_timeout=120).run()
        self.assertFalse(at.exception)
        at.selectbox(key="ai_pick_ian").set_value("out").run()
        at.number_input(key="ai_tm_ian_belt").set_value(9.0)
        at.button(key="ai_gen_ian").click().run()
        self.assertFalse(at.exception)
        belt = json.loads(META.read_text(encoding="utf-8"))[1]
        self.assertEqual((belt["treadmill_kmh"], belt["distance_m"]), (9.0, 7000.0))  # the watch's figure is kept
        prompt = next(c.value for c in at.code if "# Running Workout Audit" in c.value)
        self.assertIn("the whole run was 7.00 km", prompt)   # 1 km + 40 min at 9 km/h
        self.assertIn("Treadmill 6.0 km part", prompt)
        self.assertIn("2026-12-20: 7.0 km", prompt)
        self.assertEqual(at.selectbox(key="ai_pick_ian").value, "out")  # still the run that was picked
        self.assertEqual(at.number_input(key="ai_tm_ian_belt").value, 9.0)

        at.selectbox(key="ai_pick_ian").set_value("later").run()
        self.assertEqual(at.number_input(key="ai_tm_ian_later").value, 0.0)  # not carried to another run

        at.selectbox(key="ai_pick_ian").set_value("out").run()
        at.number_input(key="ai_tm_ian_belt").set_value(0.0)
        at.button(key="ai_gen_ian").click().run()
        self.assertFalse(at.exception)
        app = load_app_functions()
        self.assertEqual([m["distance_m"] for m in app["ProfileStore"]("Ian").load_meta()], [1000, 7000, 5000])

    def test_the_model_learns_from_the_typed_speed(self):
        app = load_app_functions()
        store = app["ProfileStore"]("Ian")
        points = store.load_run("belt")
        points.loc[600:900, "speed_ms"] = 0.0  # the belt stopped for 5 minutes
        points.to_parquet(store.run_path("belt"))
        store.update_meta({"belt": {"treadmill_kmh": 9.0}}, "test")
        clean = app["build_clean_dataset"](store, store.load_meta(), store.load_settings())
        belt, later = clean[clean["run_id"] == "belt"], clean[clean["run_id"] == "later"]
        self.assertEqual(set(belt["speed_kmh"].round(6)), {9.0})
        self.assertFalse(belt["elapsed_sec"].between(615, 885).any())
        self.assertEqual(set(later["speed_kmh"].round(6)), {10.0})  # nothing typed: the watch's speed

    def test_it_beats_the_same_run_in_the_strava_history(self):
        app = load_app_functions()
        saved = app["with_treadmill_speed"]({**self.runs[1], "treadmill_kmh": 9.0})
        strava = {**self.runs[1], "run_id": "s1", "file_hash": "s1"}
        [only] = app["combine_runs"]([strava], [saved])
        self.assertEqual((only["run_id"], only["distance_m"]), ("s1", 6000))

        META.write_text(json.dumps([{**self.runs[1], "treadmill_kmh": 9.0}]), encoding="utf-8")
        db = sqlite3.connect("my-data.db")
        pd.DataFrame([strava]).to_sql("runs", db, index=False)
        db.close()
        self.assertEqual(load_runs(), [(date(2026, 12, 20), 6.0)])


if __name__ == "__main__":
    unittest.main()
