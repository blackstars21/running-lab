"""Tests for uploading exports and for the next-step pointers. Made-up data, temporary folder."""
import io
import tempfile
import unittest
import zipfile
from pathlib import Path

import pandas as pd

from tests.test_hevy import HEADER, row
from tests.test_tcx import load_app_functions, make_tcx


class ImportTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = load_app_functions()
        self.app["DB_PATH"] = Path(tmp.name) / "test.db"  # never the real database

    def count(self, table):
        return len(self.app["_db_table"](table))

    def test_same_hevy_export_twice_adds_nothing(self):
        csv = (HEADER + row("2 Dec 2026, 07:00", "Squat (Barbell)", 0, "normal", 60, 5)).encode()
        self.assertEqual(self.app["import_hevy"](csv), "Hevy: 1 new workout(s).")
        self.assertEqual(self.app["import_hevy"](csv), "Hevy: 0 new workout(s).")
        self.assertEqual(self.count("lifting_sets"), 1)

    def test_a_table_read_is_refreshed_after_the_next_import(self):
        first = (HEADER + row("2 Dec 2026, 07:00", "Squat (Barbell)", 0, "normal", 60, 5)).encode()
        second = (HEADER + row("3 Dec 2026, 07:00", "Squat (Barbell)", 0, "normal", 60, 5)).encode()
        self.app["import_hevy"](first)
        self.assertEqual(self.count("lifting_sets"), 1)  # read once, so it is remembered
        self.app["import_hevy"](second)
        self.assertEqual(self.count("lifting_sets"), 2)  # the file changed, so it is read again

    def test_same_strava_export_twice_adds_nothing(self):
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w") as z:
            z.writestr("activities.csv", "Activity Date,Activity Type,Distance,Filename\na,Run,0.18,activities/1.tcx\n")
            z.writestr("activities/1.tcx", make_tcx())
        self.assertIn("1 new run(s)", self.app["import_strava_zip"](packed))
        self.assertIn("0 new run(s), 1 already stored", self.app["import_strava_zip"](packed))
        self.assertEqual(self.count("runs"), 1)
        self.assertEqual(self.count("trackpoints"), 60)

    def test_wrong_zip_changes_nothing(self):
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w") as z:
            z.writestr("notes.txt", "hello")
        with self.assertRaises(ValueError):
            self.app["import_strava_zip"](packed)
        self.assertFalse(self.app["DB_PATH"].exists())


class NextStepsTest(unittest.TestCase):
    def test_flags_a_long_run_jump_and_a_skipped_muscle(self):
        steps = load_app_functions()["next_steps"]
        runs = [{"start_time_utc": f"{day}T10:00:00+00:00", "distance_m": km * 1000}
                for day, km in (("2026-11-01", 5), ("2026-11-15", 5), ("2026-12-08", 6))]
        days = ["2026-11-01", "2026-11-10", "2026-11-17", "2026-11-24", "2026-12-01"]
        rows = [(d, "Squat (Barbell)", "normal") for d in days for _ in range(4)]
        rows.append(("2026-12-08", "Bench Press (Barbell)", "normal"))
        sets = pd.DataFrame(rows, columns=["date", "exercise_title", "set_type"])

        text = " ".join(steps(runs, sets, [], pd.Timestamp("2026-12-10")))
        self.assertIn("20% longer", text)                       # 6 km against 5 km
        self.assertIn("Quads (0 sets, usually 4)", text)

    def test_says_when_there_is_not_enough_data(self):
        steps = load_app_functions()["next_steps"]
        lines = steps([], None, [], pd.Timestamp("2026-12-10"))
        self.assertTrue(all("not enough data" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
