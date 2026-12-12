"""Importing the same file twice must never create duplicates. Uses made-up data in a temporary folder."""
import gzip
import tempfile
import unittest
from pathlib import Path

from tests.test_tcx import load_app_functions, make_tcx


class NoGitHub:
    """Stands in for GitHub sync so the test never touches the internet."""
    enabled = False

    def commit(self, changes, message):
        return False, "Saved on this device"


class ImportTwiceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = load_app_functions()
        self.app["DATA_ROOT"] = Path(tmp.name)  # never the real data/ folder
        self.store = self.app["ProfileStore"]("Ian", gh=NoGitHub())

    def parse(self, raw, name="run.tcx"):
        return self.app["parse_workout_bytes"](raw, name)

    def assert_one_run_stored(self):
        self.assertEqual(len(self.store.load_meta()), 1)
        self.assertEqual(len(list(self.store.runs_dir.glob("*.parquet"))), 1)

    def test_same_file_imported_twice(self):
        self.store.add_runs([self.parse(make_tcx())])
        self.store.add_runs([self.parse(make_tcx())])
        self.assert_one_run_stored()

    def test_same_file_twice_in_one_import(self):
        self.store.add_runs([self.parse(make_tcx()), self.parse(make_tcx())])
        self.assert_one_run_stored()

    def test_compressed_copy_of_the_same_file(self):
        self.store.add_runs([self.parse(make_tcx())])
        self.store.add_runs([self.parse(gzip.compress(make_tcx()), "run.tcx.gz")])
        self.assert_one_run_stored()


if __name__ == "__main__":
    unittest.main()
