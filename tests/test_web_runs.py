"""The HTML page's Training tab (web/parquet.js, web/runs.js) must read the saved run files and give
the same figures as app.py. Made-up data only."""
import json
import math
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from tests.make_web_sample import NoGitHub, build
from tests.test_tcx import load_app_functions

ROOT = Path(__file__).resolve().parents[1]

JS = """
const fs = require("fs"), path = require("path");
const P = require(process.argv[1] + "/parquet.js"), R = require(process.argv[1] + "/runs.js");
const dir = process.argv[2], meta = JSON.parse(fs.readFileSync(dir + "/runs_meta.json", "utf-8"));
const runs = R.groupMixed(meta.map(R.withTreadmillSpeed));
const file = (id) => fs.readFileSync(path.join(dir, "runs", id + ".parquet"));
console.log(JSON.stringify({
  runs, summary: R.summary(runs), table: runs.map(R.tableRow),
  files: meta.map((m) => {
    const d = R.detail(R.withTreadmillSpeed(m), R.points(file(m.run_id)));
    return { columns: P.read(file(m.run_id)), pace_line: R.paceLine(d.g), drift: R.heartRateDrift(d.g), fade: R.cadenceFade(d.g),
             cv: R.speedCv(d.g), splits: d.splits, shown: [d.distance, d.time, d.pace, d.hr, d.reading] };
  }),
}));
"""


def read_in_js(folder: Path) -> dict:
    out = subprocess.run(["node", "-e", JS, str(ROOT / "web"), str(folder)],
                         capture_output=True, text=True, encoding="utf-8", check=True).stdout
    return json.loads(out)


@unittest.skipUnless(shutil.which("node"), "Node is needed to run the page's JavaScript")
class WebRunsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.app = load_app_functions()
        cls.meta = build(Path(cls.tmp.name))  # as app.py's load_meta returns it
        cls.dir = Path(cls.tmp.name) / "ian"
        cls.web = read_in_js(cls.dir)

    def close(self, web, py, where=""):
        """Same value; numbers to within a billionth, and NaN in Python is null on the page."""
        if isinstance(py, dict):
            self.assertEqual(set(web), set(py), where)
            for k in py:
                self.close(web[k], py[k], f"{where}.{k}")
        elif isinstance(py, list):
            self.assertEqual(len(web), len(py), where)
            for i, (a, b) in enumerate(zip(web, py)):
                self.close(a, b, f"{where}[{i}]")
        elif isinstance(py, float) and math.isnan(py):
            self.assertIsNone(web, where)
        elif isinstance(py, float):
            self.assertIsNotNone(web, where)
            self.assertTrue(math.isclose(web, py, rel_tol=1e-9, abs_tol=1e-9), f"{where}: {web} != {py}")
        else:
            self.assertEqual(web, py, where)

    def test_every_column_is_read_the_same(self):
        for m, web in zip(json.loads((self.dir / "runs_meta.json").read_text()), self.web["files"], strict=True):
            df = pd.read_parquet(self.dir / "runs" / f"{m['run_id']}.parquet")
            df["time"] = (df["time"] - pd.Timestamp(0, tz="UTC")).dt.total_seconds()
            self.close(web["columns"], {c: df[c].tolist() for c in df.columns}, m["file_name"])

    def test_list_totals_and_mixed_runs(self):
        app = self.app
        runs = app["group_mixed_runs"](app["combine_runs"]([], self.meta))
        self.assertTrue(any(r.get("parts") for r in runs), "the made-up data must hold a mixed run")
        for web, py in zip(self.web["runs"], runs, strict=True):
            for key in ("run_id", "start_time_utc", "distance_m", "duration_sec", "avg_hr", "max_hr"):
                self.close(web[key], py[key], key)
            self.assertEqual([p["run_id"] for p in web.get("parts", [])], [p["run_id"] for p in py.get("parts", [])])
        dist = pd.Series([m["distance_m"] for m in runs], dtype=float)
        self.assertEqual(self.web["summary"], {"runs": len(runs), "total": f"{dist.sum() / 1000:.0f} km",
                                               "longest": f"{dist.max() / 1000:.1f} km"})
        self.assertEqual(self.web["table"], [{
            "date": app["local_date_str"](r["start_time_utc"]), "km": round(r["distance_m"] / 1000, 2),
            "pace": app["_pace"](r), "hr": round(r["avg_hr"]) if app["_has_hr"](r) else None} for r in runs])

    def test_each_run_page(self):
        app = self.app
        by_id = {m["run_id"]: m for m in self.meta}
        stored = json.loads((self.dir / "runs_meta.json").read_text())
        for entry, web in zip(stored, self.web["files"], strict=True):
            m = by_id[entry["run_id"]]
            with self.subTest(run=m["file_name"]):
                g = pd.read_parquet(self.dir / "runs" / f"{m['run_id']}.parquet").sort_values("elapsed_sec").reset_index(drop=True)
                g["speed_kmh"] = g["speed_ms"] * 3.6
                if m.get("treadmill_kmh"):
                    g["speed_kmh"] = float(m["treadmill_kmh"])
                    g["speed_ms"] = g["speed_kmh"] / 3.6
                    g["distance_m"] = g["speed_ms"] * g["elapsed_sec"]
                drift = app["heart_rate_drift"](g)
                self.close(web["drift"], drift)
                self.close(web["fade"], app["cadence_fade"](g))
                self.close(web["cv"], app["running_speed_cv"](g))
                spd = g["speed_kmh"].rolling(15, min_periods=3, center=True).median()
                self.close(web["pace_line"], (60.0 / spd).where(spd > 4.0).tolist())
                splits = app["compute_splits"](g, lambda v: 0)
                expected = [] if splits.empty else splits.drop(columns=["exp_hr", "delta"]).astype(object).to_dict("records")
                for web_row, row in zip(web["splits"], expected, strict=True):
                    for key, value in row.items():
                        missing = isinstance(value, float) and math.isnan(value)
                        self.assertEqual(web_row[key], None if missing else value, f"split {row['km']} {key}")
                self.assertEqual(web["shown"], [
                    f"{m['distance_m'] / 1000:.2f} km", app["sec_to_hms_str"](m["duration_sec"]), app["_pace"](m),
                    f"{m['avg_hr']:.0f}" if app["_has_hr"](m) else "—",
                    "" if drift is None else app["drift_reading"](drift, app["running_speed_cv"](g))])

    def test_run_list_is_loaded_like_the_app(self):
        """A run with no file is left out, and an old entry without the indoor flag gets it from the track."""
        folder = Path(self.tmp.name) / "old" / "ian"
        shutil.copytree(self.dir, folder)
        meta = json.loads((folder / "runs_meta.json").read_text())
        for m in meta:
            del m["is_indoor"]
        (folder / "runs" / f"{meta[2]['run_id']}.parquet").unlink()
        (folder / "runs_meta.json").write_text(json.dumps(meta))
        app = self.app
        app["DATA_ROOT"] = folder.parent
        py = app["ProfileStore"]("Ian", gh=NoGitHub()).load_meta()
        script = """
        const fs = require("fs"), R = require(process.argv[1]);
        global.fetch = async (url) => {
          const file = process.argv[2] + "/" + url.replace("sample/ian/", "");
          if (!fs.existsSync(file)) return { ok: false };
          const data = fs.readFileSync(file);
          return { ok: true, json: async () => JSON.parse(data), arrayBuffer: async () => new Uint8Array(data) };
        };
        R.loadRuns().then((runs) => console.log(JSON.stringify(runs)));
        """
        out = subprocess.run(["node", "-e", script, str(ROOT / "web" / "runs.js"), str(folder)],
                             capture_output=True, text=True, encoding="utf-8", check=True).stdout
        web = json.loads(out)
        keys = ("run_id", "is_indoor", "distance_m", "duration_sec")
        self.assertEqual([[m[k] for k in keys] for m in web], [[m[k] for k in keys] for m in py])
        self.assertEqual(len(web), len(meta) - 1)

    def test_empty_cells_and_long_columns(self):
        """A larger file than any made-up run: many pages, gaps, repeats, both compressions."""
        n = 200_000
        rng = np.random.default_rng(1)
        df = pd.DataFrame({
            "name": [f"run {i // 7000}" for i in range(n)],
            "noisy": rng.random(n),
            "gaps": np.where(rng.random(n) < 0.3, np.nan, rng.integers(0, 40, n).astype(float)),
            "empty": [np.nan] * n,
            "count": np.arange(n),
        })
        script = ('const P = require(process.argv[1]); console.log(JSON.stringify(P.read(require("fs").readFileSync(process.argv[2]))));')
        for compression in ("snappy", None):
            path = Path(self.tmp.name) / f"big-{compression}.parquet"
            df.to_parquet(path, index=False, compression=compression)
            out = subprocess.run(["node", "-e", script, str(ROOT / "web" / "parquet.js"), str(path)],
                                 capture_output=True, text=True, encoding="utf-8", check=True).stdout
            web = json.loads(out)
            for c in df.columns:
                got = [None if v is None else v for v in web[c]]
                want = [None if isinstance(v, float) and math.isnan(v) else v for v in df[c].tolist()]
                self.assertEqual(got, want, f"{compression} {c}")


if __name__ == "__main__":
    unittest.main()
