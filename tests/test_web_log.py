"""The HTML page's Log (web/log.js) must keep the same rules, saved shapes and pain-chart link as the
app's log_tabs/. Made-up data only."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import log_common
from log_tabs import experiments, morning, pain, rehab
from tests.make_web_sample import build

ROOT = Path(__file__).resolve().parents[1]

# Calls one function of log.js for each [name, args...] and returns the results (or the error message).
JS = """
const L = require(process.argv[1] + "/log.js");
const calls = JSON.parse(require("fs").readFileSync(0, "utf-8"));
console.log(JSON.stringify(calls.map(([name, ...args]) => {
  try { return { ok: L[name](...args) }; } catch (e) { return { error: e.message }; }
})));
"""

# Saves through a stand-in for the browser's storage, then reads back in a "reloaded" copy of log.js.
RELOAD = """
const where = process.argv[1] + "/log.js", saved = {};
global.localStorage = { getItem: (k) => (k in saved ? saved[k] : null), setItem: (k, v) => { saved[k] = String(v); } };
let L = require(where);
const entries = JSON.parse(require("fs").readFileSync(0, "utf-8"));
for (const [log, list] of Object.entries(entries)) L.save(log, list);
delete require.cache[require.resolve(where)];
L = require(where);
const back = Object.fromEntries(Object.keys(entries).map((log) => [log, L.load(log)]));
saved["running-lab:pain_log.json"] = "{damaged";
let damaged = false;
try { L.load("pain"); } catch { damaged = true; }
console.log(JSON.stringify({ back, damaged, keys: Object.keys(saved).sort(), physio: L.PHYSIO }));
"""


def node(script: str, data) -> object:
    out = subprocess.run(["node", "-e", script, str(ROOT / "web")], input=json.dumps(data),
                         capture_output=True, text=True, encoding="utf-8", check=True).stdout
    return json.loads(out)


def js(name: str, *args):
    return node(JS, [[name, *args]])[0]


def python(function, *args):
    try:
        return {"ok": function(*args)}
    except ValueError as exc:
        return {"error": str(exc)}


def shape(entry: dict) -> list:
    """Names in order, and the kind of each value. JavaScript has one kind of number."""
    kind = lambda v: "number" if type(v) in (int, float) else type(v).__name__
    return [(name, kind(value)) for name, value in entry.items()]


@unittest.skipUnless(shutil.which("node"), "Node is needed to run the page's JavaScript")
class WebLogTest(unittest.TestCase):
    def assert_same(self, web, app):
        """Same entry (ids are random) or the same message."""
        if "error" in app:
            self.assertEqual(web, app)
            return
        self.assertIn("ok", web, web)
        self.assertEqual(shape(web["ok"]), shape(app["ok"]))
        drop = lambda e: {k: v for k, v in e.items() if k != "id"}
        self.assertEqual(drop(web["ok"]), drop(app["ok"]))
        if "id" in app["ok"]:
            self.assertRegex(web["ok"]["id"], r"^[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}$")

    def test_entries_and_messages_match(self):
        day, iso = date(2026, 12, 1), "2026-12-01"
        cases = {
            ("makeMorning", morning.make_entry): [(3, 7.5, 4), (0, 0.0, 0), (None, 7.0, None), (None, 7.0, 4),
                                                  (11, 7.0, 4), (3, None, 4), (3, 25.0, 4)],
            ("makePain", pain.make_entry): [(4, " left knee ", 2.5, " Blue pair ", None), (4, "shin", None, "", False),
                                            (0, "", None, "Blue pair", True), (0, "knee", None, "", None),
                                            (0, "", 3.5, "", None), (3, "  ", None, "", None), (11, "knee", None, "", None)],
            ("makeRehab", rehab.make_entry): [("  calf   raise ", 3, 12, None, " stiff "), ("Calf raises", 1, 1, 2.5, ""),
                                              ("  ", 3, 12, None, ""), ("Calf raises", None, 12, None, ""),
                                              ("Calf raises", 3, 0, None, "")],
        }
        for (name, function), rows in cases.items():
            for args in rows:
                with self.subTest(name=name, args=args):
                    self.assert_same(js(name, iso, *args), python(function, day, *args))
        for args in [("Does it?", "slower", "count", 6, "3 reps"), (" ", "x", "", None, "y"), ("q", "c", "m", 0, "s")]:
            with self.subTest(card=args):
                self.assert_same(js("makeCard", *args), python(experiments.make_card, *args))

    def test_second_morning_replaces_the_first(self):
        old = [{"date": "2026-12-03", "soreness": 1}, {"date": "2026-12-01", "soreness": 2}]
        new = {"date": "2026-12-03", "soreness": 9}
        self.assertEqual(js("putMorning", old, new)["ok"], morning.put_entry(old, new))

    def test_exercise_list_matches(self):
        used = [{"exercise": name} for name in ("wall sit", "Calf raises", "Bridge", "ankle hops", "Bridge")]
        self.assertEqual(js("exerciseChoices", used)["ok"], rehab.exercise_choices(used))

    def test_experiment_start_and_status_match(self):
        card = {**experiments.make_card("q", "c", "m", 2, "s"), "id": "a"}
        cards = [card, {**card, "id": "b", "started": "2026-12-01"}]
        for card_id in ("a", "b", "missing"):
            self.assertEqual(js("startCard", cards, card_id, "2026-12-29"),
                             python(experiments.start_card, cards, card_id, date(2026, 12, 29)))
        for started in (None, "2026-12-28", "2026-12-16", "2026-12-15"):
            for today in (date(2026, 12, 29), date(2027, 1, 11)):
                c = {**card, "started": started}
                self.assertEqual(js("cardStatus", c, today.isoformat())["ok"], experiments.status(c, today))
                if started:
                    self.assertEqual(js("endDate", c)["ok"], log_common.end_date(c).isoformat())

    def test_long_run_pain_and_chart_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            build(Path(tmp) / "data")  # the made-up runs the page shows, one with a typed treadmill speed
            meta = json.loads((Path(tmp) / "data" / "ian" / "runs_meta.json").read_text(encoding="utf-8"))
            meta.append({**meta[0], "run_id": "walk", "sport": "walking", "distance_m": 99000})
            meta.append({**meta[0], "run_id": "late", "start_time_utc": datetime(2026, 12, 20, 17, 0, tzinfo=timezone.utc).isoformat()})
            (Path(tmp) / "data" / "ian" / "runs_meta.json").write_text(json.dumps(meta), encoding="utf-8")
            here = os.getcwd()
            os.chdir(tmp)  # load_runs reads data/ian/ from where it stands
            try:
                runs = pain.load_runs()
            finally:
                os.chdir(here)
        web_runs = js("painRuns", meta)["ok"]
        self.assertEqual([tuple(r) for r in web_runs], [(d.isoformat(), km) for d, km in runs])

        first = date(2026, 11, 30)
        entries = [pain.make_entry(first + timedelta(days=n), n % 5 and 3, "Knee" if n % 3 else "shin",
                                   None if n % 7 == 1 else 1.5, "Blue", None)
                   if n % 5 else pain.make_entry(first + timedelta(days=n), 0, "", None, "Blue", None)
                   for n in range(34)]
        entries.reverse()
        app = pain.long_run_pain(entries, runs)
        self.assertGreater(len(app), 3)
        self.assertEqual(js("longRunPain", entries, web_runs)["ok"], app)

        chart = js("painChart", entries, web_runs)["ok"]
        places = sorted({e["where"].lower() for e in app if e["pain"]})
        self.assertEqual((chart["places"], chart["rows"]), (places, app))
        self.assertEqual(chart["started"], [e for e in app if e["pain"] and e["start_km"] is not None])
        self.assertEqual(len(places), 2)
        only = js("painChart", entries, web_runs, "knee")["ok"]["rows"]
        self.assertEqual(only, [e for e in app if not e["pain"] or e["where"].lower() == "knee"])

    def test_all_four_logs_survive_a_reload_in_the_apps_shape(self):
        entries = {"morning": [morning.make_entry(date(2026, 12, 1), 2, 7.5, 3)],
                   "pain": [pain.make_entry(date(2026, 12, 1), 4, "knee", 2.5, "Blue", None)],
                   "rehab": [rehab.make_entry(date(2026, 12, 1), "Calf raises", 3, 12, None, "")],
                   "experiments": [experiments.make_card("q", "c", "m", 6, "s")]}
        out = node(RELOAD, entries)
        self.assertEqual(out["back"], entries)  # an entry the app wrote reads back unchanged
        self.assertTrue(out["damaged"])
        names = [m.LOG_PATH.name for m in (experiments, morning, pain, rehab)]
        self.assertEqual(out["keys"], sorted(f"running-lab:{n}" for n in names))
        self.assertEqual(tuple(out["physio"]), log_common.PHYSIO_EXERCISES)


if __name__ == "__main__":
    unittest.main()
