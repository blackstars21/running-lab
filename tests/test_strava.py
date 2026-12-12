"""Tests for reading a Strava export, using a made-up folder (never the real one)."""
import gzip
import tempfile
import unittest
from pathlib import Path

from tests.test_tcx import load_app_functions, make_tcx


class StravaReaderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app_functions()

    def test_compressed_tcx_with_leading_spaces(self):
        packed = gzip.compress(b"          " + make_tcx())
        df, meta = self.app["parse_workout_bytes"](packed, "123.tcx.gz")
        self.assertEqual(len(df), 60)
        self.assertEqual(meta["max_hr"], 149)

    def test_tcx_with_type_labels(self):
        tcx = make_tcx().replace(
            b"<Activities>",
            b'<Author xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:type="Application_t"/><Activities>')
        df, _ = self.app["parse_workout_bytes"](tcx, "123.tcx")
        self.assertEqual(len(df), 60)

    def test_damaged_compressed_file_is_rejected(self):
        with self.assertRaises(ValueError):
            self.app["parse_workout_bytes"](gzip.compress(make_tcx())[:40], "123.tcx.gz")

    def test_reads_only_runs_and_reports_the_rest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "activities").mkdir()
            (root / "activities" / "1.tcx.gz").write_bytes(gzip.compress(make_tcx()))
            (root / "activities.csv").write_text(
                "Activity Date,Activity Type,Filename\n"
                "a,Run,activities/1.tcx.gz\n"
                "b,Run,activities/1.tcx.gz\n"      # same run twice
                "c,Ride,activities/1.tcx.gz\n"     # not a run
                "d,Run,\n",                        # typed in by hand, no file
                encoding="utf-8",
            )
            runs, notes = self.app["read_strava_export"](root)
        self.assertEqual(len(runs), 1)
        self.assertEqual({k: len(v) for k, v in notes.items()},
                         {"not_a_run": 1, "no_file": 1, "duplicate": 1, "failed": 0})


if __name__ == "__main__":
    unittest.main()
