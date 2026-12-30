"""The HTML page's Today tab (web/today.js) must say exactly what app.py says on the same data. Made-up data only."""
import json
import random
import shutil
import subprocess
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from nav import morning_line
from tests.make_web_sample import build
from tests.test_tcx import load_app_functions

ROOT = Path(__file__).resolve().parents[1]

# Calls one function of today.js for each [name, args...].
JS = """
const T = require(process.argv[1] + "/today.js"), R = require(process.argv[1] + "/race.js");
const calls = JSON.parse(require("fs").readFileSync(0, "utf-8"));
console.log(JSON.stringify(calls.map(([name, ...args]) => (T[name] || R[name])(...args))));
"""

# Saves through a stand-in for the browser's storage.
HISTORY = """
const T = require(process.argv[1] + "/today.js"), saved = {};
const store = { getItem: (k) => (k in saved ? saved[k] : null), setItem: (k, v) => { saved[k] = String(v); } };
const rec = (day, line, save = true) => T.recordPointers(store, [line], day, save);
rec("2026-12-20", "first");
rec("2026-12-20", "second look the same day");
rec("2026-12-21", "preview of another date", false);
const kept = rec("2026-12-22", "next");
saved["running-lab:pointer_log.json"] = "{damaged";
const damaged = rec("2026-12-23", "x");
console.log(JSON.stringify({ kept, damaged, left: saved["running-lab:pointer_log.json"] }));
"""


def node(script: str, data) -> object:
    out = subprocess.run(["node", "-e", script, str(ROOT / "web")], input=json.dumps(data),
                         capture_output=True, text=True, encoding="utf-8", check=True).stdout
    return json.loads(out)


def made_up(seed: int):
    """Runs, lifting sets, pain and morning entries, and a "today" near them."""
    rng = random.Random(seed)
    today = date(2026, 11, 20) + timedelta(days=rng.randrange(140))  # before, during and after the race plan
    weeks = rng.choice([1, 4, 6, 10, 16])
    gap = rng.choice([0, 0, 0, 9])  # sometimes the newest data is old
    day = lambda: today - timedelta(days=gap + rng.randrange(weeks * 7) - (1 if gap == 0 else 0))
    runs = [{"start_time_utc": f"{day()}T{rng.randrange(24):02d}:30:00+00:00", "distance_m": rng.randrange(1000, 18000),
             "sport": rng.choice(["running"] * 9 + ["walking"])} for _ in range(rng.randrange(0, weeks * 3 + 1))]
    names = ["Squat (Barbell)", "Bench Press (Barbell)", "Lat Pulldown (Cable)", "Seated Calf Raise", "Running", "Made-up lift"]
    sets = [{"date": str(day()), "exercise_title": rng.choice(names), "set_type": rng.choice(["normal"] * 4 + ["warmup"])}
            for _ in range(rng.choice([0, weeks * 2, weeks * 20]))] or None
    pain_often = rng.choice([0, weeks // 2 + 1, weeks * 3])
    pain = [{"date": str(day()), "pain": rng.randrange(8), "where": "calf",
             "gone_next_morning": rng.choice([True, True, False, None])} for _ in range(pain_often)]
    morning = [{"date": str(today - timedelta(days=i)), "soreness": rng.randrange(11),
                "hours_slept": rng.choice([5, 5.5, 6.5, 7, 8.5]), "tiredness": rng.randrange(11)}
               for i in range(rng.randrange(0, 9))]
    unread = [f"{(today - timedelta(days=rng.randrange(60))):%b %d, %Y}, 7:05:00 AM · 5 km" for _ in range(rng.choice([0, 0, 3]))]
    return today, runs, sets, unread, pain, morning


@unittest.skipUnless(shutil.which("node"), "Node is needed to run the page's JavaScript")
class WebTodayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app_functions()

    def python_lines(self, today, runs, sets, unread, pain, morning):
        stamp = pd.Timestamp(today)
        frame = None if sets is None else pd.DataFrame(sets)
        return (self.app["next_steps"](runs, frame, unread, stamp) + self.app["plan_pointers"](runs, stamp)
                + self.app["recovery_pointers"](runs, pain, morning, stamp))

    def compare(self, cases):
        calls = []
        for today, runs, sets, unread, pain, morning in cases:
            day = str(today)
            calls += [["nextSteps", runs, sets, unread, day], ["planPointers", runs, day],
                      ["recoveryPointers", runs, pain, morning, day], ["morningLine", day, morning],
                      ["todaysRunHtml", day, runs], ["pointerReview", {"date": str(today - timedelta(days=9))}, runs, day]]
        out = node(JS, calls)
        said = []
        for i, case in enumerate(cases):
            today, runs, _sets, _unread, _pain, morning = case
            nxt, plan, recovery, line, card, review = out[6 * i:6 * i + 6]
            expected = self.python_lines(*case)
            _icon, text, done = morning_line(today, morning)
            with self.subTest(case=i, today=today):
                self.assertEqual(nxt + plan + recovery, expected)
                self.assertEqual(line, {"text": text, "done": done})
                self.assertEqual(card, self.app["todays_run_html"](today, runs))
                self.assertEqual(review, self.app["pointer_review"](
                    {"date": str(today - timedelta(days=9))}, runs, pd.Timestamp(today)))
            said += expected
        return said

    def test_random_made_up_data_reads_the_same(self):
        said = "\n".join(self.compare([made_up(seed) for seed in range(600)]))
        # the made-up data must actually reach every kind of line
        for part in ("newest data", "no run uploaded", "first runs after", "longer than your best", "shorter than your recent",
                     "in line with", "big step up", "Strava run(s)", "Muscles low", "no muscle is far below", "no workout",
                     "still there next morning", "Keep the next run easy", "at most", "no clear link", "A pattern, not proof",
                     "averaged", "favour easy", "Plan week", "race on Sun 21 Mar"):
            self.assertIn(part, said)

    def test_the_pages_made_up_runs_read_the_same(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = self.app["group_mixed_runs"](build(Path(tmp)))
        keep = ("start_time_utc", "distance_m", "sport")
        runs = [{k: m[k] for k in keep if k in m} for m in runs]
        self.compare([(date(2026, 12, 14) + timedelta(days=i), runs, None, [], [], []) for i in range(30)])

    def test_waiting_lines_and_rows_look_the_same(self):
        lines = sorted({ln for seed in range(150) for ln in self.python_lines(*made_up(seed))})
        lines += ["Pain, sleep and plan pointers could not be read.", "Pain and <b>: \"x\" & 'y'"]
        out = node(JS, [[name, ln] for ln in lines for name in ("isWaiting", "pointerHtml")])
        for i, line in enumerate(lines):
            with self.subTest(line=line):
                self.assertEqual(out[2 * i], self.app["_is_waiting"](line))
                self.assertEqual(out[2 * i + 1], self.app["pointer_html"](line))

    def test_chance_is_judged_like_the_app(self):
        rng = random.Random(1)
        pairs = [([rng.choice([0, 1, 2, 3, 5, 8]) for _ in range(rng.randrange(3, 14))],
                  [rng.choice([1, 3, 4, 6, 8, 9]) for _ in range(rng.randrange(3, 14))]) for _ in range(2000)]
        pairs += [([2] * 5, [4] * 5), ([3] * 4, [3] * 4)]
        out = node(JS, [["couldBeChance", a, b] for a, b in pairs])
        verdicts = [self.app["compare_blocks"](a, b)["verdict"] for a, b in pairs]
        self.assertEqual(out, [v in ("no clear difference", "not enough data") for v in verdicts])

    def test_each_day_is_saved_once_and_damage_is_left_alone(self):
        out = node(HISTORY, None)
        self.assertEqual(out["kept"], [{"date": "2026-12-20", "pointers": ["first"]},
                                       {"date": "2026-12-22", "pointers": ["next"]}])
        self.assertEqual((out["damaged"], out["left"]), ([], "{damaged"))


if __name__ == "__main__":
    unittest.main()
