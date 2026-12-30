"""The HTML page's pace planner (web/model.js) must give the same numbers as app.py on the same runs.
Made-up runs only. Run this file on its own with -v to see the biggest difference found."""
import json
import math
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock
from pathlib import Path

import numpy as np
import pandas as pd

from tests.test_tcx import load_app_functions

ROOT = Path(__file__).resolve().parents[1]
TOLERANCE = 1e-9  # relative, or absolute for numbers near zero

JS = """
const fs = require("fs"), M = require(process.argv[1] + "/model.js"), P = require(process.argv[1] + "/parquet.js");
const job = JSON.parse(fs.readFileSync(0, "utf-8"));
const out = {};
const clean = (settings) => job.meta.flatMap((m) => M.processRun(P.read(fs.readFileSync(job.dir + "/" + m.run_id + ".parquet")), settings, m.treadmill_kmh));
const answers = (model) => model && {
  model, confidence: M.assessModelConfidence(model),
  hr: job.speeds.map((v) => M.predictHrFromSpeed(model, v)),
  speed: job.targets.map((h) => M.predictSpeedFromHr(model, h)),
  hotter: M.predictSpeedFromHr(M.shiftModel(model, 3.7), 150),
};
out.clean = job.settings.map(clean);
const base = out.clean[0];
out.fits = {};
for (const env of ["Outdoor", "Indoor"]) for (const order of [1, 2, 3, 4]) {
  const [model] = M.modelForEnv(base, env, { ...job.settings[0], model_order: order });
  out.fits[env + order] = answers(model);
}
out.subsets = job.subsets.map((ids) => answers(M.fitHrSpeedModel(base.filter((r) => ids.includes(r.run_id)), 1, true, 21)));
out.unweighted = answers(M.fitHrSpeedModel(base, 1, false, 7));
const meta = Object.fromEntries(job.meta.map((m) => [m.run_id, m]));
out.heat = M.fitHeatModel(M.modelForEnv(base, "Outdoor", job.settings[0])[0], meta, 21);
out.calibration = job.calibration.map(([points, env, offset]) => answers(M.fitCalibrationModel(points, env, offset)));
out.zones = job.zones.map(([max, rest]) => M.buildHrZones(max, rest));
out.zone_for = job.targets.map((h) => (M.zoneForHr(M.buildHrZones(196, 52), h + 0.5) || {}).code || null);
out.t = job.t.map(([t, dof]) => [M.tTwoSided(t, dof), M.tQuantile95(dof)]);
console.log(JSON.stringify(out));
"""


def made_up_run(n: int, when: str, outdoor: bool, minutes: int, seed: int, flat: bool = False) -> pd.DataFrame:
    """Speed steps with a heart rate that follows them, plus the faults the cleaning has to remove."""
    rng = np.random.default_rng(seed)
    s = minutes * 60
    t = np.arange(s, dtype=float)
    steps = np.full(s, 9.6) if flat else np.repeat(rng.uniform(8.0, 13.0, s // 240 + 1), 240)[:s]
    speed = steps / 3.6 * (1 + rng.normal(0, 0.02, s))
    smooth = pd.Series(steps).ewm(span=60).mean().to_numpy()
    hr = np.round(48 + 9.7 * smooth + (8 if outdoor else 0) + 2.5 * (seed % 5) + t / 500 + rng.normal(0, 1.5, s))
    hr[200:206] = 228          # optical sensor spike
    hr[300:330] = np.nan       # strap dropout
    speed[400:404] *= 0.4      # sudden GPS drop
    speed[500:520] = np.nan
    cadence = np.round(rng.normal(168, 3, s))
    cadence[600:640] = 110     # walking break
    altitude = 12 + 5 * np.sin(t / 90)
    altitude[700:760] += np.arange(60) * 0.4   # steep hill
    altitude[760:] += 24
    altitude[800:815] = np.nan
    lat = np.where(t % 97 == 0, np.nan, 1.34 + t * 1e-6) if outdoor else np.full(s, np.nan)
    start = pd.Timestamp(when, tz="UTC")
    return pd.DataFrame({
        "run_id": f"run{n:02d}", "file_name": "made-up.tcx", "run_date": when[:10],
        "time": start + pd.to_timedelta(t, unit="s"), "elapsed_sec": t,
        "distance_m": np.nancumsum(speed), "altitude_m": altitude, "hr": hr, "speed_ms": speed,
        "cadence_spm": cadence, "watts": np.nan, "lat": lat, "lon": lat + 102.5,
    })


@unittest.skipUnless(shutil.which("node"), "Node is needed to run the page's JavaScript")
class WebPlannerTest(unittest.TestCase):
    biggest = 0.0
    biggest_at = "nowhere"
    compared = 0
    tied = 0.0

    @classmethod
    def setUpClass(cls):
        app = cls.app = load_app_functions()
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        dates = [("2026-03-01T22:00", True)]  # older than the 180 days the planner looks back
        dates += [(f"2026-11-{d:02d}T22:00", True) for d in (2, 5, 9, 12, 16, 19, 23, 26, 30)]
        dates += [(f"2026-12-{d:02d}T11:00", False) for d in (1, 4, 8, 11, 15, 18)]
        cls.meta = []
        for n, (when, outdoor) in enumerate(dates):
            df = made_up_run(n, when, outdoor, minutes=18 + n % 4 * 5, seed=n)
            df.to_parquet(folder / f"run{n:02d}.parquet", index=False)
            entry = {"run_id": f"run{n:02d}", "weather": {"dew_c": 21.0 + (n * 7 % 11) / 2} if outdoor else None}
            if n == 12:
                entry["treadmill_kmh"] = 9.4  # typed in by hand
            cls.meta.append(entry)
        defaults = app["default_settings"]()
        cls.settings = [defaults, {**defaults, "bin_sec": 10, "hr_lag_sec": 0},
                        {**defaults, "filter_dropouts": False, "exclude_hills": False, "min_cadence_spm": 100,
                         "cutoff_pace_sec": 450, "bin_sec": 30, "hr_lag_sec": 40},
                        {**defaults, "bin_sec": 1}]  # "Raw points"

        def stage(env, v, hr, date="2026-12-05"):
            return {"date": date, "env": env, "speed_kmh": v, "hr": hr}

        both = [stage("Indoor", 9, 139), stage("Indoor", 10, 148), stage("Indoor", 11.5, 161),
                stage("Outdoor", 9, 150, "2026-12-12"), stage("Outdoor", 10.5, 163, "2026-12-13")]
        indoor = [stage("Indoor", 9, 139), stage("Indoor", "10", "148"), stage("Indoor", 11.5, 161)]
        sets = [both, indoor, indoor[:2],
                [stage("Indoor", 10, 148), stage("Indoor", 10, 150), stage("Outdoor", 9, 150), stage("Outdoor", 9, 153)],  # one speed each
                [stage("Indoor", 9, 150), stage("Indoor", 11, 152), stage("Outdoor", 9, 160), stage("Outdoor", 11, 161)],  # flat slope
                [stage("Outdoor", 9, 150), stage("Outdoor", 9.2, 170), stage("Outdoor", 9.1, 140)],
                [{"env": "Outdoor", "speed_kmh": 10, "hr": 160}, {"env": "Indoor", "speed_kmh": 10, "hr": 150}, stage("Indoor", 40, 150), stage("Indoor", 9, None)],
                [stage("Indoor", 10, 150)], []]
        cls.calibration = [[p, env, 10.0] for p in sets for env in ("Outdoor", "Indoor")]
        cls.speeds = [6.0, 8.4, 9.0, 10.9, 12.5, 16.0]
        cls.targets = [95, 125, 138, 150, 162, 175, 196]
        cls.subsets = [["run01"], ["run01", "run02"], ["run01", "run02", "run03"], ["run10", "run13"]]
        cls.zones = [[196, 52], [185, 61], [203, 47], [150, 130]]
        cls.t = [[t, dof] for t in (0.0, 0.3, 1.7, 2.9, 12.0) for dof in (1, 2, 3, 4, 7, 12, 31, 80)]
        job = {"dir": str(folder), "meta": cls.meta, "settings": cls.settings, "calibration": cls.calibration,
               "speeds": cls.speeds, "targets": cls.targets, "subsets": cls.subsets, "zones": cls.zones, "t": cls.t}
        run = subprocess.run(["node", "-e", JS, str(ROOT / "web")], input=json.dumps(job),
                             capture_output=True, text=True, encoding="utf-8")
        assert run.returncode == 0, run.stderr
        cls.web = json.loads(run.stdout)

        class Store:
            def run_path(self, run_id):
                return folder / f"{run_id}.parquet"

        cls.clean = [app["build_clean_dataset"](Store(), cls.meta, s) for s in cls.settings]

    @classmethod
    def tearDownClass(cls):
        print(f"\nPlanner: {cls.compared} numbers compared, biggest difference {cls.biggest:.1e} (at {cls.biggest_at}), allowed {TOLERANCE:.0e}. Isotonic model with equal speeds: {cls.tied:.2f} bpm apart")

    def close(self, web, py, where):
        if isinstance(py, dict):
            self.assertEqual(set(web), set(py), where)
            for k in py:
                self.close(web[k], py[k], f"{where}.{k}")
        elif isinstance(py, (list, tuple, np.ndarray)):
            self.assertEqual(len(web), len(py), where)
            for i, (a, b) in enumerate(zip(web, py)):
                self.close(a, b, f"{where}[{i}]")
        elif py is None or isinstance(py, (str, bool, np.bool_)):
            self.assertEqual(web, py, where)
        elif math.isnan(py):
            self.assertIsNone(web, where)
        else:
            self.assertIsNotNone(web, where)
            diff = abs(web - float(py))
            diff = diff / abs(float(py)) if abs(float(py)) > 1 else diff
            cls = type(self)
            cls.compared += 1
            if diff > cls.biggest:
                cls.biggest, cls.biggest_at = diff, where
            self.assertLessEqual(diff, TOLERANCE, f"{where}: page {web} != app {py}")

    def answers(self, web, model, where):
        app = self.app
        if model is None:
            self.assertIsNone(web, where)
            return
        self.assertIsNotNone(web, where)
        model = dict(model)
        model["run_intercepts"] = {k: {**v, "time": pd.Timestamp(v["time"]).timestamp()}
                                   for k, v in model["run_intercepts"].items()}
        page = dict(web["model"])
        self.close(page, model, where)
        self.close(web["confidence"], app["assess_model_confidence"](model), where + " confidence")
        self.close(web["hr"], [[float(x) for x in app["predict_hr_from_speed"](model, v)] for v in self.speeds], where + " hr")
        self.close(web["speed"], [app["predict_speed_from_hr"](model, h) for h in self.targets], where + " speed")
        self.close(web["hotter"], app["predict_speed_from_hr"](app["shift_model"](model, 3.7), 150), where + " hotter")

    def test_run_cleaning(self):
        for i, (web, py) in enumerate(zip(self.web["clean"], self.clean, strict=True)):
            self.assertGreater(len(py), 100)
            self.assertEqual(len(web), len(py), f"settings {i}")
            for column in ("run_id", "run_date", "is_indoor", "elapsed_sec", "speed_ms", "speed_kmh", "hr", "cadence_spm", "n_pts"):
                self.close([r[column] for r in web], py[column].tolist(), f"settings {i} {column}")
            self.close([r["time"] for r in web], [t.timestamp() for t in py["time"]], f"settings {i} time")

    def test_fits_and_predictions(self):
        used = set()
        for env in ("Outdoor", "Indoor"):
            for order in (1, 2, 3, 4):
                # Isotonic only: the app sorts speeds in no fixed order when two are exactly equal (a typed
                # treadmill speed makes many), so here it is asked to keep them in time order, as the page does.
                with mock.patch.object(np, "argsort", lambda a, *args, **kw: a.argsort(kind="stable")):
                    model, _ = self.app["model_for_env"](self.clean[0], env, {**self.settings[0], "model_order": order})
                used.add(model["order"])
                self.answers(self.web["fits"][f"{env}{order}"], model, f"{env} order {order}")
        self.assertEqual(used, {1, 2, 3, 4}, "the made-up runs must reach all four model types")
        for ids, web in zip(self.subsets, self.web["subsets"], strict=True):
            self.answers(web, self.app["fit_hr_speed_model"](self.clean[0][self.clean[0]["run_id"].isin(ids)]), f"runs {ids}")
        self.answers(self.web["unweighted"],
                     self.app["fit_hr_speed_model"](self.clean[0], weight_settled=False, half_life_days=7), "unweighted")

    def test_isotonic_with_equal_speeds(self):
        """The app exactly as it runs: equal speeds may come out in another order, so allow 1 bpm."""
        model, _ = self.app["model_for_env"](self.clean[0], "Indoor", {**self.settings[0], "model_order": 3})
        page = self.web["fits"]["Indoor3"]
        gaps = [abs(page["hr"][i][0] - float(self.app["predict_hr_from_speed"](model, v)[0])) for i, v in enumerate(self.speeds)]
        type(self).tied = max(gaps)
        self.assertLessEqual(max(gaps), 1.0)

    def test_heat_cost(self):
        model, _ = self.app["model_for_env"](self.clean[0], "Outdoor", self.settings[0])
        meta = {m["run_id"]: m for m in self.meta}
        heat = self.app["fit_heat_model"](model, meta, 21)
        self.assertIsNotNone(heat)
        heat.pop("points")
        self.close(self.web["heat"], heat, "heat")
        from scipy import stats
        self.close(self.web["t"], [[2 * stats.t.sf(t, dof), stats.t.ppf(0.95, dof)] for t, dof in self.t], "Student t")

    def test_calibration(self):
        for (points, env, offset), web in zip(self.calibration, self.web["calibration"], strict=True):
            self.answers(web, self.app["fit_calibration_model"](points, env, offset), f"{env} {points}")

    def test_zones(self):
        app = self.app
        self.close(self.web["zones"], [app["build_hr_zones"](a, b) for a, b in self.zones], "zones")
        zones = app["build_hr_zones"](196, 52)
        self.assertEqual(self.web["zone_for"], [(app["zone_for_hr"](zones, h + 0.5) or {}).get("code") for h in self.targets])


if __name__ == "__main__":
    unittest.main()
