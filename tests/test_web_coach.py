"""The HTML page's Coach tab (web/coach.js) must write exactly the prompt app.py writes. Made-up data only."""
import json
import os
import random
import shutil
import subprocess
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

import log_common
from tests.make_web_sample import build, build_history
from tests.test_tcx import load_app_functions

ROOT = Path(__file__).resolve().parents[1]

# Reads the files the app wrote, the way the page does, and builds each prompt asked for.
JS = """
const fs = require("fs"), web = process.argv[1];
const C = require(web + "/coach.js"), M = require(web + "/model.js"), R = require(web + "/runs.js"),
  P = require(web + "/parquet.js"), T = require(web + "/training.js");
const job = JSON.parse(fs.readFileSync(0, "utf-8"));
const file = (id) => fs.readFileSync(job.dir + "/ian/runs/" + id + ".parquet");
const meta = job.meta.map(R.withTreadmillSpeed);
const settings = { ...M.DEFAULTS, ...job.settings };
const zones = M.buildHrZones(settings.hr_max, settings.hr_rest);
const clean = meta.flatMap((m) => M.processRun(P.read(file(m.run_id)), settings, m.treadmill_kmh));
const history = R.readHistory(job.db ? fs.readFileSync(job.db) : null);
const source = (logs) => ({
  runs: () => R.combineRuns(history.runs, meta), sets: () => history.sets, unread: () => T.unreadStrava(history),
  log: (name) => { if (logs[name] === "damaged") throw new Error("damaged"); return logs[name] || []; },
});
const prompts = job.prompts.map((q) => C.bundle({
  readings: R.points(file(q.id)), run: meta.find((m) => m.run_id === q.id), meta, settings, zones,
  calPoints: q.cal, clean: q.clean ? clean : [], env: q.env, goal: q.goal, rpe: q.rpe, notes: q.notes,
  blockSec: q.block, treadmill: q.treadmill, context: ["", "## Now", "  - facts"],
}));
const contexts = job.contexts.map(([day, logs]) => C.context(source(logs), day).join("\\n"));
const byId = Object.fromEntries(meta.map((m) => [m.run_id, m]));
console.log(JSON.stringify({ prompts, contexts, trend: C.trendLine(clean, settings, zones, byId),
  goals: job.days.map(C.goal), rules: C.HOW_TO_ANSWER, changes: job.changes.map(([a, b]) => C.trendChange(a, b)) }));
"""


def made_up_logs(seed: int, today: date) -> dict:
    rng = random.Random(seed)
    day = lambda back=30: str(today - timedelta(days=rng.randrange(-2, back)))  # noqa: E731
    pain = [{"date": day(rng.choice([4, 30, 40])), "pain": p, "where": "right  calf\n" if p else "",
             "start_km": rng.choice([None, 3, 3.5, 10.0]) if p else None, "gone_next_morning": rng.choice([True, False, None])}
            for p in (rng.choice([0, 1, 2, 4, 5, 6, 8]) for _ in range(rng.choice([0, 1, 3, 9])))]
    morning = [{"date": str(today - timedelta(days=i)), "soreness": rng.randrange(11),
                "hours_slept": rng.choice([5, 5.5, 6.5, 7.25, 8]), "tiredness": rng.randrange(11)}
               for i in sorted(rng.sample(range(10), rng.choice([0, 1, 4, 9])))]
    rehab = [{"date": day(rng.choice([10, 40])), "exercise": rng.choice(["Calf raises", "calf  raises", "Tibialis raises", "Made-up hop"]),
              "sets": rng.randrange(1, 4), "reps": rng.randrange(5, 20), "weight_kg": rng.choice([None, 0, 7.5, 20.0]),
              "notes": rng.choice(["", "", "felt\nstiff"])} for _ in range(rng.choice([0, 1, 6]))]
    cards = [{"question": "Does it help?", "change": "slow\nlowering", "weeks": rng.randrange(1, 5),
              "started": rng.choice([None, day(40)])} for _ in range(rng.choice([0, 2]))]
    return {"pain": pain, "morning": morning, "rehab": rehab, "experiments": cards}


FILES = {"pain": "pain_log.json", "morning": "morning_log.json", "rehab": "rehab_log.json", "experiments": "experiments.json"}


@unittest.skipUnless(shutil.which("node"), "Node is needed to run the page's JavaScript")
class WebCoachTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp, old = tempfile.TemporaryDirectory(), os.getcwd()
        cls.addClassCleanup(tmp.cleanup)
        os.chdir(tmp.name)  # so nothing of the real my-data/ is ever read
        cls.addClassCleanup(os.chdir, old)
        cls.folder = Path(tmp.name) / "data"
        cls.meta = build(cls.folder)
        cls.db = Path(tmp.name) / "my-data.db"
        build_history(cls.db)
        cls.app = load_app_functions()
        cls.app["DATA_ROOT"], cls.app["DB_PATH"] = cls.folder, cls.db
        cls.settings = cls.app["default_settings"]()
        cls.zones = cls.app["build_hr_zones"](cls.settings["hr_max"], cls.settings["hr_rest"])
        cls.store = cls.app["ProfileStore"]("Ian")
        cls.clean = cls.app["build_clean_dataset"](cls.store, cls.meta, cls.settings)
        cls.cal = cls.store.load_calibration()

    def run_js(self, prompts=(), contexts=(), days=(), changes=(), db=None):
        job = {"dir": str(self.folder), "db": str(db or self.db), "meta": self.meta, "settings": self.settings,
               "prompts": list(prompts), "contexts": list(contexts), "days": list(days), "changes": list(changes)}
        out = subprocess.run(["node", "-e", JS, str(ROOT / "web")], input=json.dumps(job), capture_output=True,
                             text=True, encoding="utf-8")
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_the_prompt_about_a_run_is_the_same(self):
        app, goals = self.app, ["Zone 2 aerobic base", "Long run", self.app["INTERVAL_GOALS"][0]]
        jobs = []
        for n, m in enumerate(self.meta):
            saved = float(m.get("treadmill_kmh") or 0)
            base = {"id": m["run_id"], "env": "Auto", "goal": goals[n % 3], "rpe": None, "notes": "", "block": 0,
                    "treadmill": saved, "cal": self.cal, "clean": True}
            jobs += [base,
                     {**base, "env": "Outdoor", "rpe": 7, "notes": "5 h sleep,\n heavy legs", "block": 10, "cal": []},
                     {**base, "env": "Indoor", "block": 30, "treadmill": 9.7, "cal": [], "clean": False},
                     {**base, "block": 120, "cal": self.cal[:2]}]
        out = self.run_js(jobs)
        for q, got in zip(jobs, out["prompts"]):
            run = next(m for m in self.meta if m["run_id"] == q["id"])
            text, summary, chart = app["build_ai_analysis_bundle"](
                self.store.load_run(q["id"]), run, self.meta, self.settings, self.zones, q["cal"],
                self.clean if q["clean"] else pd.DataFrame(), q["env"], q["goal"], q["rpe"], q["notes"], q["block"],
                q["treadmill"], ["", "## Now", "  - facts"])
            with self.subTest(run=q["id"], env=q["env"], block=q["block"]):
                self.assertEqual(got["text"], text)
                for key in ("run_env", "primary_zone", "has_cal"):
                    self.assertEqual(got["summary"][key], summary[key])
                for key in ("settled_delta", "drift_pct"):
                    if pd.isna(summary[key]):
                        self.assertIsNone(got["summary"][key])
                    else:
                        self.assertAlmostEqual(got["summary"][key], summary[key], 7)
                self.assertEqual(len(got["chart"]), len(chart))
        said = "\n".join(p["text"] for p in out["prompts"])
        for part in ("one part of a longer run", "Heart rate: not recorded", "Each km", "Every 10 seconds", "Weather:",
                     "not known yet", "a guess, not measured", "treadmill speed I typed in", "Against what the figures"):
            self.assertIn(part, said)

    def test_the_records_are_summed_up_the_same(self):
        app = self.app
        days = [date(2026, 12, 1) + timedelta(days=i) for i in range(0, 118, 3)] + [date(2027, 3, d) for d in (19, 20, 21, 22)]
        days += [date(2027, 1, d) for d in range(1, 9)]
        jobs = [(str(d), made_up_logs(n, d)) for n, d in enumerate(days)]
        jobs.append(("2026-12-29", {"pain": "damaged", "rehab": "damaged"}))
        out = self.run_js(contexts=jobs)
        folder = self.folder / "ian"
        for (day, logs), got in zip(jobs, out["contexts"]):
            for name, file in FILES.items():
                entries = logs.get(name, [])
                (folder / file).write_text("not json" if entries == "damaged" else json.dumps(entries), encoding="utf-8")
            log_common._checked.clear()  # or a file read a moment ago is trusted
            with self.subTest(day=day):
                self.assertEqual(got, "\n".join(app["coach_context"](date.fromisoformat(day))))
        for file in FILES.values():
            (folder / file).unlink(missing_ok=True)
        said = "\n".join(out["contexts"])
        for part in ("REST", "EASY ONLY", "OK for the planned run", "too low", "set(s)", "Average of", "Changing:",
                     "none logged", "Sunday is fine too", "is over", "Could not be read", "Already ran"):
            self.assertIn(part, said)

    def test_close_to_the_race_the_longest_run_is_named(self):
        runs = self.folder / "ian"
        saved = (runs / "runs_meta.json").read_bytes()
        later = {**self.meta[0], "run_id": "later", "file_hash": "later", "run_date": "2027-02-20",
                 "start_time_utc": "2027-02-20T00:00:00+00:00", "distance_m": 14200.0, "duration_sec": 6000.0}
        shutil.copy(runs / "runs" / f"{self.meta[0]['run_id']}.parquet", runs / "runs" / "later.parquet")
        self.addCleanup((runs / "runs" / "later.parquet").unlink)
        self.addCleanup((runs / "runs_meta.json").write_bytes, saved)
        self.meta = [*self.meta, later]
        (runs / "runs_meta.json").write_text(json.dumps(self.meta), encoding="utf-8")
        text = self.run_js(contexts=[("2027-03-05", {})])["contexts"][0]
        self.assertEqual(text, "\n".join(self.app["coach_context"](date(2027, 3, 5))))
        self.assertIn("My longest run in the last 8 weeks was 14.2 km", text)

    def test_no_history_and_no_logs(self):
        missing = self.db.with_name("none.db")
        self.app["DB_PATH"] = missing
        self.addCleanup(self.app.__setitem__, "DB_PATH", self.db)
        out = self.run_js(contexts=[("2026-12-29", {})], db="")
        self.assertIn("Not recorded:", out["contexts"][0])

    def test_instructions_goals_and_trend(self):
        days = [date(2026, 12, 7) + timedelta(days=i) for i in range(110)]
        rng = random.Random(3)
        pairs = [([rng.uniform(6, 7) for _ in range(rng.randrange(2, 6))], [rng.uniform(5.8, 7.2) for _ in range(3)])
                 for _ in range(300)] + [([6.5] * 3, [6.0] * 3)]
        out = self.run_js(days=[str(d) for d in days], changes=pairs)
        self.assertEqual(out["rules"], self.app["COACH_HOW_TO_ANSWER"])
        self.assertEqual(out["goals"], [self.app["coach_goal"](d) for d in days])
        for (a, b), got in zip(pairs, out["changes"]):
            want = self.app["trend_change"](a, b)
            self.assertEqual(got["verdict"], want["verdict"])
            if "diff_sec" in want:
                for ours, theirs in (("diff", "diff_sec"), ("low", "low_sec"), ("high", "high_sec")):
                    self.assertAlmostEqual(got[ours], want[theirs], 6)
        ctx = {"settings": self.settings, "clean_all": self.clean, "zones": self.zones,
               "meta_by_id": {m["run_id"]: m for m in self.meta}}
        self.assertEqual(out["trend"], self.app["fitness_trend_line"](ctx) or "")


if __name__ == "__main__":
    unittest.main()
