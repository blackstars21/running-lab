"""The online server (online/worker.js) copies some of app.py's rules. These run both on the same made-up
cases. Skipped if Node isn't installed."""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
import log_common  # noqa: E402
import real  # noqa: E402


@unittest.skipUnless(shutil.which("node"), "needs Node")
class OnlineServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = real.load_app()

    def js(self, expression: str):
        code = ("import * as w from './online/worker.js';"
                f"console.log(JSON.stringify({expression}))")
        out = subprocess.run(["node", "--input-type=module", "-e", code], cwd=ROOT, capture_output=True,
                             text=True, check=True)
        return json.loads(out.stdout)

    def test_the_workers_own_tests_pass(self):
        out = subprocess.run(["node", "--test", "online/worker.test.mjs"], cwd=ROOT, capture_output=True, text=True,
                             encoding="utf-8")
        self.assertEqual(out.returncode, 0, out.stdout)

    def test_default_settings_match(self):
        self.assertEqual(self.js("w.DEFAULTS"), self.app.default_settings())

    def test_log_merge_matches(self):
        a, b, c = {"id": "a", "n": 1}, {"id": "b", "n": 2}, {"date": "2026-12-01", "n": 3}
        changed = {"id": "a", "n": 9}
        for case in ([[a, b], [changed, b], [a, b, c]], [[a, b], [a], [changed, b]], [[], [c], [a]],
                     [[a], [a], []], [[a], [], [changed]]):
            self.assertEqual(self.js(f"w.merge(...{json.dumps(case)})"), log_common.merge(*case), case)

    def test_duplicate_runs_match(self):
        saved = {"file_hash": "x", "start_time_utc": "2026-12-01T10:00:00+00:00", "duration_sec": 1800}
        cases = [("x", "2026-12-09T10:00:00+00:00", 600), ("y", "2026-12-01T10:01:00+00:00", 1750),
                 ("y", "2026-12-01T10:02:00+00:00", 1800), ("y", "2026-12-01T10:00:00+00:00", 900)]
        for file_hash, start, duration in cases:
            meta = {"file_hash": file_hash, "start_time_utc": start, "duration_sec": duration}
            self.assertEqual(self.js(f"Boolean(w.findDuplicate({json.dumps(meta)}, [{json.dumps(saved)}]))"),
                             bool(self.app.find_duplicate(meta, [saved])), meta)


if __name__ == "__main__":
    unittest.main()
