"""The Coach prompt and page: one next run first, short, honest about gaps (made-up data only)."""
import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

from tests.test_tcx import APP, load_app_functions

app = load_app_functions()
SETTINGS = app["default_settings"]()
ZONES = app["build_hr_zones"](195, 58)
CAL = [{"date": "2027-01-05", "env": "Indoor", "speed_kmh": v, "hr": h} for v, h in ((8.5, 149), (9.5, 160), (10.5, 170), (11.5, 181))]


def points(minutes=30, kmh=8.5, hr=150.0):
    n = minutes * 60 + 1
    return pd.DataFrame({"run_id": "r", "file_name": "secret name.fit", "run_date": "2027-01-14",
                         "time": pd.date_range("2027-01-14T11:00", periods=n, freq="s", tz="UTC"),
                         "elapsed_sec": [float(i) for i in range(n)], "distance_m": [i * kmh / 3.6 for i in range(n)],
                         "altitude_m": float("nan"), "hr": hr, "speed_ms": kmh / 3.6, "cadence_spm": 168.0, "watts": 0.0,
                         "lat": float("nan"), "lon": float("nan")})


META = {"run_id": "r", "file_hash": "r", "file_name": "secret name.fit", "start_time_utc": "2027-01-14T11:00:00+00:00",
        "run_date": "2027-01-14", "duration_sec": 1800.0, "distance_m": 4250.0, "is_indoor": True, "avg_hr": 150.0,
        "max_hr": 150, "sport": "running"}


def prompt(goal="Zone 2 aerobic base", effort=None, detail=0, cal=CAL, notes="", **kw):
    return app["build_ai_analysis_bundle"](points(**kw), META, [META], SETTINGS, ZONES, cal, pd.DataFrame(), "Auto",
                                           goal, effort, notes, detail, 0.0, ["", "## Now", "  - facts"])[0]


class CoachPromptTest(unittest.TestCase):
    def test_instructions_come_last_and_ask_for_one_short_answer(self):
        text = prompt()
        self.assertGreater(text.index("## How to answer"), text.index("## Now"))
        self.assertTrue(text.endswith(app["COACH_HOW_TO_ANSWER"]))
        rules = app["COACH_HOW_TO_ANSWER"]
        for part in ("at most 120 words", "**Next run:**", "**Stop or skip if:**", "Pick one session", "Give no workout",
                     "instead of guessing", "Do not name an injury"):
            self.assertIn(part, rules)
        self.assertLess(rules.index("**Next run:**"), rules.index("**Why:**"))

    def test_nothing_is_made_up_for_effort_heart_rate_or_calibration(self):
        text = prompt(hr=float("nan"), cal=[])
        self.assertIn("How hard it felt: not recorded", text)
        self.assertIn("Heart rate: not recorded", text)
        self.assertIn("not known yet", text)
        self.assertNotIn("nan", text)
        self.assertIn("How hard it felt: 7/10", prompt(effort=7))

    def test_minute_by_minute_only_for_intervals_or_when_asked(self):
        steady = prompt()
        self.assertIn("Each km", steady)
        self.assertNotIn("Every 60 seconds", steady)
        self.assertIn("Every 60 seconds", prompt(goal=app["INTERVAL_GOALS"][0]))
        self.assertIn("Every 10 seconds", prompt(detail=10))

    def test_the_file_name_is_left_out(self):
        self.assertNotIn("secret name", prompt())

    def test_notes_stay_on_one_line(self):
        self.assertIn("- My notes: heavy legs ## Now\n", prompt(notes="heavy legs\n## Now"))

    def test_goal_comes_from_the_plan(self):
        for day, goal in ((date(2027, 1, 12), app["INTERVAL_GOALS"][0]), (date(2027, 1, 5), app["INTERVAL_GOALS"][2]),
                          (date(2027, 1, 14), "Zone 2 aerobic base"), (date(2027, 1, 16), "Long run"),
                          (date(2027, 1, 13), "Zone 2 aerobic base")):
            self.assertEqual(app["coach_goal"](day), goal)


class CoachPageTest(unittest.TestCase):
    def test_one_tap_makes_the_prompt_and_answers_belong_to_one_run(self):
        tmp, old = tempfile.TemporaryDirectory(), os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, old)
        runs = Path("data/ian/runs")
        runs.mkdir(parents=True)
        metas = []
        for rid, day in (("easy", "2027-01-14"), ("long", "2027-01-16")):
            metas.append({**META, "run_id": rid, "file_hash": rid, "run_date": day, "start_time_utc": f"{day}T11:00:00+00:00"})
            points().assign(run_id=rid, run_date=day).to_parquet(runs / f"{rid}.parquet")
        Path("data/ian/runs_meta.json").write_text(json.dumps(metas), encoding="utf-8")
        at = AppTest.from_file(str(APP), default_timeout=120).run()
        self.assertFalse(at.exception)
        self.assertEqual(at.selectbox(key="ai_intent_ian_long").value, "Long run")  # newest run, goal already chosen
        at.button(key="ai_gen_ian").click().run()
        self.assertFalse(at.exception)
        text = next(c.value for c in at.code if "## How to answer" in c.value)
        self.assertIn("How hard it felt: not recorded", text)

        at.selectbox(key="ai_rpe_ian_long").set_value(9)
        at.text_input(key="ai_notes_ian_long").set_value("calf tight").run()
        at.selectbox(key="ai_pick_ian").set_value("easy").run()
        self.assertEqual(at.selectbox(key="ai_intent_ian_easy").value, "Zone 2 aerobic base")
        self.assertIsNone(at.selectbox(key="ai_rpe_ian_easy").value)
        self.assertEqual(at.text_input(key="ai_notes_ian_easy").value, "")


if __name__ == "__main__":
    unittest.main()
