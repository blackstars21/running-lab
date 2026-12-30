"""The HTML page's calendar, lifts, weekly chart and Data problems (web/sqlite.js, web/training.js) must read the
history database and give the same figures as app.py. Made-up data only."""
import json
import random
import shutil
import subprocess
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from tests.make_web_sample import build, build_history
from tests.test_tcx import load_app_functions

ROOT = Path(__file__).resolve().parents[1]

JS = """
const fs = require("fs"), web = process.argv[1];
const T = require(web + "/training.js"), R = require(web + "/runs.js");
const { database, meta, month } = JSON.parse(fs.readFileSync(0, "utf-8"));
const past = R.readHistory(fs.readFileSync(database)), saved = meta.map(R.withTreadmillSpeed);
const runs = R.combineRuns(past.runs, saved), grouped = R.groupMixed(runs), sets = past.sets || [];
const names = T.exerciseCounts(sets), muscles = Object.keys(require(web + "/today.js").MUSCLES);
const first = past.runs[0] && past.points(past.runs[0].run_id);
console.log(JSON.stringify({
  history: past.runs, sets: past.sets, runs, grouped,
  counts: names, unmapped: T.unmapped(sets),
  sessions: names.map(([n]) => T.liftSessions(sets, n)),
  muscle: muscles.map((m) => [T.muscleWeeks(sets, m), T.strengthIndex(sets, m)]),
  weekly: T.weeklyRunning(grouped), days: T.activityDays(grouped, past.sets), month: T.monthWeeks(month),
  unread: T.unreadStrava(past), problems: T.problems(past, saved),
  points: first && R.tidy(R.columnsOf(first)),
}));
"""


def read_in_js(database: Path, meta: list, month: str = "2026-12") -> dict:
    out = subprocess.run(["node", "-e", JS, str(ROOT / "web")],
                         input=json.dumps({"database": str(database), "meta": meta, "month": month}),
                         capture_output=True, text=True, encoding="utf-8", check=True).stdout
    return json.loads(out)


def random_hevy(seed: int) -> bytes:
    """Made-up workouts with every awkward case: blanks, warm-ups, single and very high reps, unknown names."""
    rng = random.Random(seed)
    names = ["Squat (Barbell)", "Leg Extension (Machine)", "Bench Press (Barbell)", "Lat Pulldown (Cable)",
             "Pull Up", "Plank", "Running", "Made-up lift", 'Odd "name", with comma', "Deadlift (Barbell)"]
    lines = ["title,start_time,end_time,description,exercise_title,superset_id,exercise_notes,set_index,set_type,"
             "weight_kg,reps,distance_km,duration_seconds,rpe"]
    day = datetime(2026, 6, 1, 18, 0)
    for _ in range(rng.randrange(1, 45)):
        day += timedelta(days=rng.choice([1, 2, 3, 5, 16]))
        for name in rng.sample(names, rng.randrange(1, 6)):
            quoted = '"' + name.replace('"', '""') + '"'
            for i in range(rng.randrange(1, 5)):
                kind = rng.choice(["normal"] * 4 + ["warmup", "failure"])
                kg = rng.choice(["", "0", "20", "42.5", "60", "100", "100"])
                reps = rng.choice(["", "1", "3", "8", "12", "13", "20"])
                lines.append(f'W,"{day:%d %b %Y, %H:%M}",,,{quoted},,,{i},{kind},{kg},{reps},,,')
    return "\n".join(lines).encode()


@unittest.skipUnless(shutil.which("node"), "Node is needed to run the page's JavaScript")
class WebTrainingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        folder = Path(cls.tmp.name)
        cls.meta = build(folder)
        cls.app = build_history(folder / "history.db")
        cls.database = folder / "history.db"
        cls.web = read_in_js(cls.database, cls.meta)
        cls.history = cls.app["_db_table"]("runs").to_dict("records")
        cls.sets = cls.app["load_dashboard_sets"]()
        cls.saved = [cls.app["with_treadmill_speed"](m) for m in cls.meta]
        cls.runs = cls.app["combine_runs"](cls.history, cls.saved)
        cls.grouped = cls.app["group_mixed_runs"](cls.runs)

    def number(self, web, py):
        if py is None or pd.isna(py):
            self.assertIsNone(web)
        else:
            self.assertAlmostEqual(web, py, places=8)

    def test_database_is_read_like_pandas_reads_it(self):
        self.assertEqual(len(self.web["history"]), len(self.history))
        for web, py in zip(self.web["history"], self.history):
            for key in ("run_id", "file_name", "file_hash", "start_time_utc", "weather", "sport"):
                self.assertEqual(web[key], py[key])
            for key in ("distance_m", "duration_sec", "avg_hr", "max_hr", "elev_gain_m", "is_indoor"):
                self.number(web[key], py[key])
        points = self.app["_query_db"]("SELECT * FROM trackpoints WHERE run_id = ?", (self.history[0]["run_id"],))
        got = self.web["points"]
        self.assertEqual(got["n"], len(points))
        for col in ("hr", "speed_ms", "lat", "lon", "distance_m", "altitude_m", "cadence_spm", "elapsed_sec"):
            for web, py in zip(got[col], pd.to_numeric(points[col])):
                self.number(web, py)
        self.assertEqual(got["time"][0], pd.Timestamp(points["time"].iloc[0]).timestamp())

    def test_runs_are_combined_and_joined_like_the_app(self):
        for web, py in ((self.web["runs"], self.runs), (self.web["grouped"], self.grouped)):
            self.assertEqual([m["run_id"] for m in web], [m["run_id"] for m in py])
            for a, b in zip(web, py):
                self.number(a["distance_m"], b["distance_m"])
                self.number(a["duration_sec"], b["duration_sec"])

    def test_a_run_saved_twice_counts_once(self):
        """The same run in the history and in the app, including one with a treadmill speed typed in."""
        rng = random.Random(3)

        def run(treadmill=False):
            start = datetime(2026, 12, 1) + timedelta(seconds=rng.randrange(40) * 45)
            m = {"start_time_utc": start.isoformat() + "+00:00", "duration_sec": rng.choice([600, 660, 900]),
                 "distance_m": rng.randrange(500, 3000), "file_hash": rng.choice("abcdefghij")}
            return {**m, "treadmill_kmh": 9.0} if treadmill else m

        cases = [([run() for _ in range(rng.randrange(5))], [run(rng.random() < .4) for _ in range(rng.randrange(5))])
                 for _ in range(400)]
        script = ('const R = require(process.argv[1] + "/runs.js"), c = JSON.parse(require("fs").readFileSync(0, "utf-8"));'
                  "console.log(JSON.stringify(c.map(([h, s]) => R.combineRuns(h, s))));")
        out = subprocess.run(["node", "-e", script, str(ROOT / "web")], input=json.dumps(cases),
                             capture_output=True, text=True, encoding="utf-8", check=True).stdout
        for (history, saved), got in zip(cases, json.loads(out)):
            self.assertEqual(got, self.app["combine_runs"](history, saved))

    def test_the_made_up_data_reaches_every_problem(self):
        for table in self.web["problems"]:
            self.assertTrue(table["rows"], table["title"])

    def test_data_problems_match(self):
        said = {p["title"]: p["rows"] for p in self.web["problems"]}
        app, day = self.app, self.app["local_date_str"]
        self.assertEqual(said["Strava runs that could not be read"], [[r] for r in app["unread_strava_runs"](self.history)])
        self.assertEqual(said["Runs with odd or missing figures"],
                         [[day(m["start_time_utc"]), round(m["distance_m"] / 1000, 2), why]
                          for m, why in reversed(app["odd_runs"](self.runs))])
        self.assertEqual(said["Saved in the app but not in the Strava export"],
                         [[day(m["start_time_utc"]), round(m["distance_m"] / 1000, 2)]
                          for m in self.saved if not app["find_duplicate"](m, self.history)])
        self.check_lift_problems(self.web, self.sets)

    def check_lift_problems(self, web, sets):
        said = {p["title"]: p["rows"] for p in web["problems"]}
        known = {n for names in self.app["MUSCLE_EXERCISES"].values() for n in names} | set(self.app["CONDITIONING_EXERCISES"])
        self.assertEqual(said["Exercises with no muscle group"], [[n] for n in sorted(set(sets["exercise_title"]) - known)])
        jumps = [[r.date.strftime("%d %b %Y"), r.exercise, round(r.before, 1), round(r.after, 1)]
                 for r in self.app["lift_jumps"](sets).itertuples()]
        # two exercises on the same day may come in either order
        self.assertEqual(sorted(said["Big jumps in lifting strength"]), sorted(jumps))

    def check_lifts(self, web, sets):
        app = self.app
        counts = sets.groupby("exercise_title")["start_time"].nunique().sort_values(ascending=False, kind="stable")
        self.assertEqual(web["counts"], [[n, int(c)] for n, c in counts.items()])
        for name, got in zip(counts.index, web["sessions"]):
            py = app["lift_sessions"](sets, name)
            self.assertEqual(len(got), len(py), name)
            for a, b in zip(got, py.to_dict("records")):
                for key in ("sets", "top_weight", "top_reps", "est_1rm"):
                    self.number(a[key], b[key])
        weekly = app["weekly_sets_per_muscle"](sets)
        last = pd.to_datetime(sets["date"]).max()
        last -= pd.Timedelta(days=last.weekday())
        for muscle, (weeks, index) in zip(app["MUSCLE_EXERCISES"], web["muscle"]):
            mine = weekly[weekly["muscle"] == muscle]
            expected = []
            if not mine.empty:
                every = pd.date_range(mine["week_start"].min(), last, freq="7D")
                values = mine.set_index(pd.to_datetime(mine["week_start"]))["sets"].reindex(every, fill_value=0)
                expected = [[d.strftime("%Y-%m-%d"), v] for d, v in values.items()]
            self.assertEqual(weeks, expected, muscle)
            py = app["muscle_strength_index"](sets, muscle)
            self.assertEqual([(r["month"], r["exercises"]) for r in index], list(zip(py["month"], py["exercises"])), muscle)
            for a, b in zip(index, py["score"]):
                self.number(a["score"], b)

    def test_lift_figures_match(self):
        self.check_lifts(self.web, self.sets)

    def test_random_workouts_match(self):
        for seed in range(12):
            with self.subTest(seed=seed), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "history.db"
                app = load_app_functions()
                app["DB_PATH"] = path
                app["import_hevy"](random_hevy(seed))
                sets = app["load_dashboard_sets"]()
                web = read_in_js(path, [])
                self.check_lifts(web, sets)
                self.check_lift_problems(web, sets)
                self.assertEqual(web["days"], app["activity_days"]([], sets))

    def test_calendar_and_weekly_running_match(self):
        app = self.app
        days = app["activity_days"](self.grouped, self.sets)
        self.assertEqual(sorted(self.web["days"]), sorted(days))
        for key, value in days.items():
            self.assertEqual(self.web["days"][key]["gym"], value["gym"])
            self.number(self.web["days"][key]["run_km"], value["run_km"])
        self.assertEqual(self.web["month"], [[d and d.isoformat() for d in w] for w in app["month_weeks"](2026, 12)])
        km = app["weekly_running_distance"](self.grouped)
        longest = app["long_run_progress"](self.grouped)
        self.assertEqual([w[0] for w in self.web["weekly"]], list(km["week_start"]))
        for row, total, long in zip(self.web["weekly"], km["km"], longest["km"]):
            self.number(row[1], total)
            self.number(row[2], long)

    def test_a_long_record_and_a_missing_table(self):
        """Text too big for one page of the file is still read whole, and a database with no runs is not an error."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.db"
            app = load_app_functions()
            app["DB_PATH"] = path
            name = "Very long name " * 2000
            app["import_hevy"](("title,start_time,exercise_title,set_index,set_type,weight_kg,reps,distance_km,"
                                f'duration_seconds,rpe\nW,"01 Dec 2026, 08:00",{name},0,normal,50,5,,,\n').encode())
            web = read_in_js(path, [])
            self.assertEqual(web["sets"][0]["exercise_title"], name)
            self.assertEqual((web["history"], web["unread"]), ([], []))


if __name__ == "__main__":
    unittest.main()
