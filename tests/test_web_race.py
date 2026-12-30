"""The HTML page's Race tab (web/race.js) must say exactly what app.py says, day by day. No run data is used."""
import ast
import contextlib
import html
import json
import shutil
import subprocess
import unittest
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
WANTED = {"race_week_index", "planned_run", "todays_run_html", "race_week_html", "render_race",
          "sec_to_pace_str", "speed_kmh_to_pace_sec", "kmh_to_pace_str"}


def load_race_code(shown: list) -> dict:
    """Run only the Race parts of app.py, with a stand-in for Streamlit that records what it draws."""
    def wanted(node):
        if isinstance(node, ast.FunctionDef):
            return node.name in WANTED
        if isinstance(node, ast.Assign):
            names = [n.id for t in node.targets for n in ast.walk(t) if isinstance(n, ast.Name)]
            return any(n.startswith(("RACE_", "PLAN_", "REP_", "EASY_", "THRESHOLD_")) for n in names)
        return False

    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    tree.body = [n for n in tree.body if wanted(n)]
    st = SimpleNamespace(markdown=lambda text, **_: shown.append(text), caption=lambda *_: None,
                         expander=lambda *_, **__: contextlib.nullcontext())
    space = {"date": date, "timedelta": timedelta, "esc": html.escape, "st": st, "section": lambda _: None,
             "np": SimpleNamespace(isfinite=lambda v: abs(v) < float("inf")),
             "local_date_str": lambda ts: ts}
    exec("from __future__ import annotations", space)
    exec(compile(ast.Module(body=tree.body, type_ignores=[]), "app.py", "exec",
                 flags=__import__("__future__").annotations.compiler_flag), space)
    return space


JS = """
const R = require(process.argv[1]);
const days = JSON.parse(process.argv[2]);
console.log(JSON.stringify(days.map((d) => ({
  run: R.plannedRun(d), card: R.todaysRunHtml(d), week: R.raceWeekHtml(d),
  tab: [R.heroHtml(d), R.howHtml(), R.barsHtml(d), R.weeksHtml(d), R.splitHtml(), R.rulesHtml()],
}))));
"""


@unittest.skipUnless(shutil.which("node"), "Node is needed to run the page's JavaScript")
class WebRaceTest(unittest.TestCase):
    def test_every_day_matches_app(self):
        # from before the plan starts to after the race
        days = [date(2026, 12, 1) + timedelta(days=i) for i in range(130)]
        out = subprocess.run(["node", "-e", JS, str(ROOT / "web" / "race.js"), json.dumps([d.isoformat() for d in days])],
                             capture_output=True, text=True, encoding="utf-8", check=True).stdout
        shown: list = []
        app = load_race_code(shown)
        for day, web in zip(days, json.loads(out), strict=True):
            app["pd"] = SimpleNamespace(Timestamp=SimpleNamespace(now=lambda **_: day.isoformat()))
            shown.clear()
            app["render_race"]()
            with self.subTest(day=day):
                self.assertEqual(web["run"], app["planned_run"](day))
                self.assertEqual(web["card"], app["todays_run_html"](day, []))
                self.assertEqual(web["week"], app["race_week_html"](day))
                self.assertEqual(web["tab"], shown)

    def test_today_is_singapore_date(self):
        js = ("const R = require(process.argv[1]);"
              "console.log(R.todayInSingapore(new Date('2026-12-28T15:59:00Z')), R.todayInSingapore(new Date('2026-12-28T16:00:00Z')))")
        out = subprocess.run(["node", "-e", js, str(ROOT / "web" / "race.js")], capture_output=True, text=True, check=True).stdout
        self.assertEqual(out.split(), ["2026-12-28", "2026-12-29"])


if __name__ == "__main__":
    unittest.main()
