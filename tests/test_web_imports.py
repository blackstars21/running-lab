"""The HTML page's Strava and Hevy imports (web/imports.js) must give the same history database as app.py, and
one the Streamlit app can read. Made-up data only."""
import gzip
import io
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

import pandas as pd

from tests.make_web_sample import HEVY_HEAD, build_history, gpx_or_tcx, hevy_csv, strava_zip
from tests.test_tcx import load_app_functions

ROOT = Path(__file__).resolve().parents[1]
TABLES = {"lifting_sets": ["start_time", "exercise_title", "set_index"], "runs": ["start_time_utc"],
          "strava_listed": None, "trackpoints": ["run_id", "elapsed_sec"]}

# arguments: web folder, database in (may not exist), database out, then the files to import
JS = """
const fs = require("fs"), I = require(process.argv[1] + "/imports.js");
const [from, to, ...files] = process.argv.slice(2);
(async () => {
  let db = fs.existsSync(from) ? new Uint8Array(fs.readFileSync(from)) : null;
  for (const file of files) {
    const bytes = fs.readFileSync(file);
    try {
      const r = file.endsWith(".csv") ? I.hevy(db, new Uint8Array(bytes)) : await I.strava(db, new Blob([bytes]));
      db = r.bytes;
      console.log(r.message);
    } catch (e) { console.log("error: " + e.message); }
  }
  if (db) fs.writeFileSync(to, db);
})();
"""


def read(path: Path, table: str) -> pd.DataFrame:
    db = sqlite3.connect(path)
    try:
        frame = pd.read_sql(f"SELECT * FROM {table}", db)
    finally:
        db.close()
    keys = TABLES.get(table)
    return frame.sort_values(keys, kind="stable").reset_index(drop=True) if keys else frame


def check(path: Path) -> str:
    db = sqlite3.connect(path)
    try:
        return db.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        db.close()


def zipped(files: dict, method=zipfile.ZIP_DEFLATED) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", method) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return out.getvalue()


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class WebImportsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.hevy = self.file("hevy.csv", hevy_csv())
        self.strava = self.file("strava.zip", strava_zip().getvalue())

    def file(self, name: str, data: bytes) -> Path:
        path = self.dir / name
        path.write_bytes(data)
        return path

    def run_js(self, before: str, after: str, *files: Path) -> list[str]:
        done = subprocess.run(["node", "-e", JS, "--", str(ROOT / "web"), str(self.dir / before), str(self.dir / after), *map(str, files)],
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.splitlines()

    def same(self, ours: str, theirs: Path):
        self.assertEqual(check(self.dir / ours), "ok")
        for table in TABLES:
            pd.testing.assert_frame_equal(read(self.dir / ours, table), read(theirs, table), obj=table, check_exact=False, rtol=1e-9)

    def test_same_database_as_the_app(self):
        said = self.run_js("none.db", "web.db", self.strava, self.hevy)
        self.assertEqual(said, ["Strava: 10 new run(s), 0 already stored, 0 unreadable.", "Hevy: 47 new workout(s)."])
        app = build_history(self.dir / "app.db")
        self.same("web.db", self.dir / "app.db")

        # the app reads it, and finds nothing new in the same exports
        app["DB_PATH"] = self.dir / "web.db"
        self.assertEqual(app["import_strava_zip"](strava_zip()), "Strava: 0 new run(s), 10 already stored, 0 unreadable.")
        self.assertEqual(app["import_hevy"](hevy_csv()), "Hevy: 0 new workout(s).")

    def test_twice_adds_nothing(self):
        self.run_js("none.db", "once.db", self.strava, self.hevy)
        said = self.run_js("once.db", "twice.db", self.strava, self.hevy)
        self.assertEqual(said, ["Strava: 0 new run(s), 10 already stored, 0 unreadable.", "Hevy: 0 new workout(s)."])
        self.assertEqual(check(self.dir / "twice.db"), "ok")
        for table in TABLES:
            pd.testing.assert_frame_equal(read(self.dir / "once.db", table), read(self.dir / "twice.db", table), obj=table)

    def test_adds_to_the_apps_database_like_the_app(self):
        """A newer export on top of a history the app wrote, with another table that must be left alone."""
        app = build_history(self.dir / "app.db")
        db = sqlite3.connect(self.dir / "app.db")
        db.execute("CREATE TABLE other (note TEXT, n INTEGER, x REAL, b BLOB)")
        rows = [("é" * 5000, -(2 ** 40), 5.0, b"\x00\x01"), (None, 300, None, None), ("", -1, -0.5, b"")]
        db.executemany("INSERT INTO other VALUES (?,?,?,?)", rows)
        db.commit()
        db.close()
        shutil.copyfile(self.dir / "app.db", self.dir / "start.db")

        from datetime import datetime, timezone
        start = datetime(2026, 12, 29, 22, 0, tzinfo=timezone.utc)
        newer = self.file("newer.zip", zipped({
            "activities.csv": "Activity Date,Activity Type,Distance,Filename,Distance\n"
                              '"Dec 29, 2026, 10:00:00 PM",Trail Run,"1,004.5",activities/1.tcx.gz,9\n'
                              '"Dec 29, 2026, 11:00:00 PM",Run,5,activities/2.fit,9\n',
            "activities/1.tcx.gz": gzip.compress(gpx_or_tcx(start, 20, 9.0, True, True, 7)),
            "activities/2.fit": b"not a watch file",
            "media/photo.jpg": b"never unpacked",
        }))
        more = self.file("more.csv", (HEVY_HEAD + "\n"
                                      'Late,"Dec 30, 2026, 5:35 PM",,"a ""note""\nover two lines",Squat (Barbell),,,0,normal,80,5,,,8.5\n'
                                      'Late,"Dec 30, 2026, 5:35 PM",,,Squat (Barbell),,,0,normal,80,5,,,\n'
                                      'Push,"7 Sep 2026, 18:30",,,Bench Press (Barbell),,,0,normal,61,8,,,\n').encode("utf-8-sig"))
        said = self.run_js("start.db", "web.db", newer, more)
        self.assertEqual(said, ["Strava: 1 new run(s), 0 already stored, 1 unreadable.", "Hevy: 1 new workout(s)."])
        self.assertEqual(app["import_strava_zip"](io.BytesIO(newer.read_bytes())), said[0])
        self.assertEqual(app["import_hevy"](more.read_bytes()), said[1])
        self.same("web.db", self.dir / "app.db")
        db = sqlite3.connect(self.dir / "web.db")
        self.assertEqual(db.execute("SELECT * FROM other").fetchall(), rows)
        db.close()

    def test_a_failed_import_changes_nothing(self):
        good = hevy_csv()
        broken = [
            self.file("cut.csv", good[:-12]),
            self.file("other.csv", b"a,b\n1,2\n"),
            self.file("date.csv", good.replace(b"07 Sep 2026", b"31 Sep 2026", 1)),
            self.file("not.zip", b"hello"),
            self.file("other.zip", zipped({"notes.txt": "x"})),
            self.file("half.zip", self.strava.read_bytes()[:-500]),
        ]
        damaged = bytearray(zipped({"activities.csv": "Activity Date,Activity Type,Distance,Filename\n"}, zipfile.ZIP_STORED))
        damaged[damaged.index(b"Activity Type")] = ord("a")
        broken.append(self.file("damaged.zip", bytes(damaged)))
        self.run_js("none.db", "start.db", self.strava, self.hevy)
        before = (self.dir / "start.db").read_bytes()
        said = self.run_js("start.db", "after.db", *broken)
        self.assertEqual([line[:7] for line in said], ["error: "] * len(broken), said)
        self.assertEqual((self.dir / "after.db").read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
