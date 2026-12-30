"""The HTML page's More tab (web/files.js) must read watch files like app.py, and the run files and backup it
writes must be readable by the Streamlit app. Made-up data only."""
import base64
import gzip
import io
import json
import math
import shutil
import struct
import subprocess
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from tests.make_web_sample import NoGitHub, gpx_or_tcx
from tests.test_tcx import load_app_functions

ROOT = Path(__file__).resolve().parents[1]
START = datetime(2026, 12, 10, 22, 0, tzinfo=timezone.utc)

JS = """
const fs = require("fs"), path = require("path"), F = require(process.argv[1] + "/files.js"), R = require(process.argv[1] + "/runs.js");
const dir = process.argv[2];
(async () => {
  const out = {};
  for (const name of JSON.parse(fs.readFileSync(0, "utf-8"))) {
    try {
      const { columns, meta } = await F.parseWorkout(new Uint8Array(fs.readFileSync(path.join(dir, name))), name);
      const bytes = F.writeParquet(columns);
      fs.writeFileSync(path.join(dir, name + ".parquet"), bytes);
      out[name] = { meta, json: F.json([meta]) };
    } catch (e) { out[name] = { error: e.message }; }
  }
  const good = Object.keys(out).filter((n) => out[n].meta);
  const all = F.stack(good.map((n) => require(process.argv[1] + "/parquet.js").read(fs.readFileSync(path.join(dir, n + ".parquet")))));
  fs.writeFileSync(path.join(dir, "backup.zip"), F.zip([["trackpoints.parquet", F.writeParquet(all)], ["runs_meta.json", new TextEncoder().encode(F.json(good.map((n) => out[n].meta)))]]));
  console.log(JSON.stringify(out));
})();
"""


def fit_file(records: list[dict], sport: int | None = 1, big: bool = False, short_times: bool = False, developer: bool = False) -> bytes:
    """A made-up FIT file. Each record: seconds after START and whatever the watch recorded."""
    end = ">" if big else "<"
    # name: (field number, struct code, base type, nothing-recorded value, how the watch stores it)
    fields = {"hr": (3, "B", 0x02, 0xFF, int), "cad": (4, "B", 0x02, 0xFF, int), "frac": (53, "B", 0x02, 0xFF, lambda v: round(v * 128)),
              "distance": (5, "I", 0x86, 0xFFFFFFFF, lambda v: round(v * 100)), "speed": (73, "I", 0x86, 0xFFFFFFFF, lambda v: round(v * 1000)),
              "altitude": (78, "I", 0x86, 0xFFFFFFFF, lambda v: round((v + 500) * 5)), "watts": (7, "H", 0x84, 0xFFFF, int),
              "lat": (0, "i", 0x85, 0x7FFFFFFF, lambda v: int(v * 2 ** 31 / 180)), "lon": (1, "i", 0x85, 0x7FFFFFFF, lambda v: int(v * 2 ** 31 / 180))}

    def definition(local, number, specs, dev=False):
        out = bytes([0x40 | local | (0x20 if dev else 0), 0, int(big)]) + struct.pack(end + "HB", number, len(specs))
        out += b"".join(bytes(s) for s in specs)
        return out + (bytes([1, 0, 2, 0]) if dev else b"")

    size = {"B": 1, "H": 2, "I": 4, "i": 4}
    specs = [(n, size[c], t) for n, c, t, _, _ in fields.values()]
    body = definition(0, 20, [(253, 4, 0x86), *specs], developer) + definition(1, 20, specs, developer)
    epoch = int((START - datetime(1989, 12, 31, tzinfo=timezone.utc)).total_seconds())
    last = None
    for r in records:
        stamp = epoch + r["s"]
        values = b"".join(struct.pack(end + code, miss if r.get(name) is None else store(r[name])) for name, (_, code, _, miss, store) in fields.items())
        extra = b"\x07\x00" if developer else b""
        if short_times and last is not None and stamp - last < 32:
            body += bytes([0x80 | (1 << 5) | (stamp & 0x1F)]) + values + extra
        else:
            body += bytes([0]) + struct.pack(end + "I", stamp) + values + extra
        last = stamp
    if sport is not None:
        body += definition(2, 18, [(5, 1, 0x00)]) + bytes([2, sport])
    header = struct.pack("<BBHI4s", 12, 16, 2100, len(body), b".FIT")
    return header + body + b"\x00\x00"


def records(outdoor: bool, n: int = 900) -> list[dict]:
    out, dist = [], 0.0
    for s in range(n):
        speed = 2.6 + 0.2 * math.sin(s / 40)
        dist += speed
        r = {"s": s, "hr": 140 + s // 60, "cad": 84, "frac": 0.5, "distance": dist, "speed": speed, "altitude": 10 + 4 * math.sin(s / 100), "watts": 210}
        if outdoor:
            r["lat"], r["lon"] = 1.341 + s * 2e-5, 103.925 + s * 1e-5
        if 100 <= s < 130:
            r["hr"] = r["speed"] = r["watts"] = None
        out.append(r)
    return out


def gpx(points: list[str], kind: str = "running") -> bytes:
    return ('<?xml version="1.0"?>\n<gpx xmlns="http://www.topografix.com/GPX/1/1" xmlns:gpxtpx="http://www.garmin.com/xmlschemas/TrackPointExtension/v1">'
            f"<trk><name>Made &amp; up</name><type>{kind}</type><trkseg>" + "".join(points) + "</trkseg></trk></gpx>").encode()


def gpx_points(n: int = 700) -> list[str]:
    out = []
    for s in range(n):
        lat = 1.341 + s * 2.4e-5 + (0.01 if s == 300 else 0)  # one GPS jump
        when = (START + timedelta(hours=8, seconds=s, milliseconds=250)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "+08:00"
        hr = "" if 50 <= s < 80 else f"<gpxtpx:hr>{138 + s // 50}</gpxtpx:hr>"
        out.append(f'<trkpt lat="{lat:.7f}" lon="103.9250000"><ele>{12 + 6 * math.sin(s / 60):.1f}</ele><time>{when}</time>'
                   f"<extensions><gpxtpx:TrackPointExtension>{hr}<gpxtpx:cad>{85 + s % 3}</gpxtpx:cad></gpxtpx:TrackPointExtension></extensions></trkpt>")
    return out


def tcx_with_gaps() -> bytes:
    """Distance that repeats, stops for a long while and goes missing; a watch speed in the wrong unit."""
    points, dist = [], 0.0
    for s in range(800):
        if not 200 <= s < 260:
            dist += 3.0
        shown = "" if 400 <= s < 412 else f"<DistanceMeters>{3.0 * 3 * (dist // 9):.1f}</DistanceMeters>"
        points.append(f"<Trackpoint><Time>{(START + timedelta(seconds=s)).strftime('%Y-%m-%dT%H:%M:%SZ')}</Time>{shown}"
                      f"<HeartRateBpm><Value>{150 if s % 97 else 0}</Value></HeartRateBpm><Cadence>170</Cadence>"
                      "<Extensions><ns3:TPX><ns3:Speed>10.8</ns3:Speed><ns3:RunCadence></ns3:RunCadence></ns3:TPX></Extensions></Trackpoint>")
    points.append(points[5])  # the same moment twice
    return ('  \n<TrainingCenterDatabase xmlns="x" xmlns:ns3="y" xmlns:xsi="z" xsi:schemaLocation="a b"><Activities>'
            '<Activity Sport="Running"><Lap><Track>' + "".join(points) + "</Track></Lap></Activity></Activities></TrainingCenterDatabase>").encode()


FILES = {
    "outdoor.tcx": gpx_or_tcx(START, 25, 9.5, True, True, 1),
    "treadmill-no-hr.tcx": gpx_or_tcx(START, 18, 10.0, False, False, 2),
    "gaps.tcx": tcx_with_gaps(),
    "walk.gpx": gpx(gpx_points(), "walking"),
    "bare.gpx": gpx([f"<trkpt><time>2026-12-10T22:00:{s:02d}Z</time></trkpt>" for s in range(40)], ""),
    "outdoor.fit": fit_file(records(True)),
    "treadmill.fit": fit_file(records(False), sport=10, big=True, developer=True),
    "short-times.fit": fit_file(records(True, 300), sport=None, short_times=True),
    "two-in-one.fit": fit_file(records(True, 60)) + fit_file([{**r, "s": r["s"] + 100} for r in records(True, 60)]),
    "packed.tcx.gz": gzip.compress(gpx_or_tcx(START, 12, 9.0, True, True, 3)),
    "misnamed.gpx": fit_file(records(True, 100)),
    "short.tcx": gpx_or_tcx(START, 0.2, 9.0, True, True, 4),
    "broken.gpx": gpx(gpx_points(30))[:-40],
    "empty.tcx": b"<TrainingCenterDatabase></TrainingCenterDatabase>",
    "cut.fit": fit_file(records(True, 100))[:200],
}


def node(script: str, *args: str, stdin: str = "") -> str:
    return subprocess.run(["node", "-e", script, *args], input=stdin, capture_output=True, text=True, encoding="utf-8", check=True).stdout


@unittest.skipUnless(shutil.which("node"), "Node is needed to run the page's JavaScript")
class WebWatchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        for name, data in FILES.items():
            (cls.dir / name).write_bytes(data)
        cls.web = json.loads(node(JS, str(ROOT / "web"), str(cls.dir), stdin=json.dumps(list(FILES))))
        cls.app = load_app_functions()
        cls.py = {}
        for name, data in FILES.items():
            try:
                cls.py[name] = cls.app["parse_workout_bytes"](data, name)
            except Exception as exc:
                cls.py[name] = str(exc)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def good(self):
        return [n for n in FILES if not isinstance(self.py[n], str)]

    def assert_same(self, written: pd.DataFrame, expected: pd.DataFrame, where: str):
        self.assertEqual(list(written.columns), list(expected.columns), where)
        self.assertEqual(len(written), len(expected), where)
        for col in expected.columns:
            a, b = written[col], expected[col].reset_index(drop=True)
            if col == "time":
                self.assertEqual(str(a.dt.tz), "UTC", where)
                self.assertTrue((a.astype("datetime64[us, UTC]") == b.astype("datetime64[us, UTC]")).all(), where)
            elif col in ("run_id", "file_name", "run_date"):
                self.assertEqual(a.tolist(), b.tolist(), f"{where} {col}")
            else:
                np.testing.assert_allclose(a.to_numpy(float), b.to_numpy(float), rtol=1e-9, atol=1e-9, err_msg=f"{where} {col}")

    def test_same_summary_and_readings_as_the_app(self):
        self.assertEqual(sorted(set(FILES) - set(self.good())), ["broken.gpx", "cut.fit", "empty.tcx", "short.tcx"])
        for name in self.good():
            with self.subTest(file=name):
                df, meta = self.py[name]
                self.assertNotIn("error", self.web[name], self.web[name].get("error"))
                self.assertEqual(self.web[name]["meta"], meta)
                self.assertEqual(list(self.web[name]["meta"]), list(meta))
                self.assert_same(pd.read_parquet(self.dir / f"{name}.parquet"), df, name)

    def test_files_the_app_refuses_are_refused(self):
        for name in set(FILES) - set(self.good()):
            with self.subTest(file=name):
                self.assertIn("error", self.web[name])

    def test_the_app_reads_a_run_saved_by_the_page(self):
        folder = self.dir / "shared"
        runs = folder / "ian" / "runs"
        runs.mkdir(parents=True)
        for name in self.good():
            shutil.copy(self.dir / f"{name}.parquet", runs / f"{self.web[name]['meta']['run_id']}.parquet")
        # only the first of each run id, as the page refuses the others as duplicates
        metas = list({m["run_id"]: m for m in (self.web[n]["meta"] for n in self.good())}.values())
        (folder / "ian" / "runs_meta.json").write_text(json.dumps(metas))
        app = load_app_functions()
        app["DATA_ROOT"] = folder
        store = app["ProfileStore"]("Ian", gh=NoGitHub())
        loaded = store.load_meta()
        self.assertEqual(len(loaded), len(metas))
        settings = app["default_settings"]()
        self.assertFalse(app["build_clean_dataset"](store, loaded, settings).empty)
        for m in loaded:
            self.assertEqual(list(store.load_run(m["run_id"]).columns), app["RAW_COLS"])
        # the app adds its own run beside them and leaves the page's files as they were
        before = {p.name: p.read_bytes() for p in runs.glob("*.parquet")}
        store.add_runs([app["parse_workout_bytes"](gpx_or_tcx(START - timedelta(days=3), 10, 9.0, True, True, 9), "later.tcx")])
        self.assertEqual({p: (runs / p).read_bytes() for p in before}, before)
        self.assertEqual(len(store.load_meta()), len(metas) + 1)

    def test_json_keeps_pythons_decimals(self):
        for name in self.good():
            df, meta = self.py[name]
            self.assertEqual(json.loads(self.web[name]["json"]), [meta])
            self.assertEqual(self.web[name]["json"], json.dumps([meta], indent=2), name)

    def test_backup_opens_and_holds_every_reading(self):
        with zipfile.ZipFile(self.dir / "backup.zip") as z:
            self.assertIsNone(z.testzip())
            every = pd.read_parquet(io.BytesIO(z.read("trackpoints.parquet")))
            self.assertEqual(len(json.loads(z.read("runs_meta.json"))), len(self.good()))
        self.assert_same(every, pd.concat([self.py[n][0] for n in self.good()], ignore_index=True), "backup")

    def test_duplicates_are_found_like_the_app(self):
        metas = [self.py[n][1] for n in self.good()]
        near = {**metas[0], "file_hash": "other", "start_time_utc": "2026-12-10T22:01:00+00:00", "duration_sec": metas[0]["duration_sec"] * 1.1}
        far = {**near, "start_time_utc": "2026-12-09T22:00:00+00:00"}
        cases = [(m, metas[:i]) for i, m in enumerate(metas)] + [(near, metas[:1]), (far, metas[:1]), (metas[3], metas)]
        script = """const R = require(process.argv[1]);
        console.log(JSON.stringify(JSON.parse(require("fs").readFileSync(0, "utf-8")).map(([m, all]) => R.findDuplicate(m, all))));"""
        web = json.loads(node(script, str(ROOT / "web" / "runs.js"), stdin=json.dumps(cases)))
        expected = [self.app["find_duplicate"](m, all_) for m, all_ in cases]
        self.assertEqual(web, expected)
        self.assertTrue(any(expected) and not all(expected))

    def test_step_test_stages(self):
        """The same windows, medians, drift and saved fields as app.py's render_calibrate."""
        app = self.app
        df = self.py["outdoor.tcx"][0]
        opts = {"warmup": 5, "count": 5, "length": 5, "trim": 2}
        script = """const F = require(process.argv[1] + "/files.js"), R = require(process.argv[1] + "/runs.js"), o = JSON.parse(process.argv[3]);
        const s = F.stages(R.points(require("fs").readFileSync(process.argv[2])), o);
        console.log(JSON.stringify([s, s.map((x) => F.calPoint("2026-12-11", "Outdoor", x.speed, x.hr, x.label))]));"""
        stages, points = json.loads(node(script, str(ROOT / "web"), str(self.dir / "outdoor.tcx.parquet"), json.dumps(opts)))
        rs = df.sort_values("elapsed_sec").copy()
        rs["t"], rs["speed_kmh"] = rs["elapsed_sec"] / 60, rs["speed_ms"] * 3.6
        expected = []
        for k in range(opts["count"]):
            t0 = opts["warmup"] + k * opts["length"]
            ts, t1 = t0 + min(opts["trim"], opts["length"] - 0.5), t0 + opts["length"]
            s = rs[(rs["t"] >= ts) & (rs["t"] <= t1)]
            if s.empty or s["hr"].dropna().empty:
                continue
            hrs = s.dropna(subset=["hr"])
            drift = float(np.polyfit(hrs["t"], hrs["hr"], 1)[0])
            expected.append((f"S{k + 1} ({ts:.1f}–{t1:.1f}m)", round(float(s["speed_kmh"].median()), 2),
                             round(float(hrs["hr"].mean()), 1), round(drift, 2)))
        self.assertEqual([(s["label"], s["speed"], s["hr"], s["drift"]) for s in stages], expected)
        self.assertEqual(len(expected), 4)  # the fifth window is past the end of the run
        for point, (label, speed, hr, _) in zip(points, expected):
            self.assertEqual(point, {"date": "2026-12-11", "env": "Outdoor", "speed_kmh": speed,
                                     "pace": app["kmh_to_pace_str"](speed), "hr": hr, "note": label})


if __name__ == "__main__":
    unittest.main()
