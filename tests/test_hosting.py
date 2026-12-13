"""Tests that nothing is lost when the hosted app restarts. A stand-in plays GitHub."""
import gzip
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import log_common
from tests.test_tcx import load_app_functions

SETTINGS = {"GITHUB_TOKEN": "made-up", "GITHUB_REPO": "someone/somewhere"}


class Reply:
    def __init__(self, status, content=b""):
        self.status_code, self.content = status, content


def database(rows: int) -> bytes:
    """A tiny history file with `rows` runs, gzipped."""
    db = sqlite3.connect("made.db")
    db.execute("CREATE TABLE runs (n)")
    db.executemany("INSERT INTO runs VALUES (?)", [(i,) for i in range(rows)])
    db.commit()
    db.close()
    packed = gzip.compress(Path("made.db").read_bytes())
    Path("made.db").unlink()
    return packed


def count() -> int:
    db = sqlite3.connect("my-data.db")
    try:
        return db.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
    finally:
        db.close()


class RestoreHistoryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        old = os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, old)
        Path("seed").mkdir()
        log_common.HISTORY_SEED.write_bytes(database(3))

    def restore(self, reply, settings=SETTINGS):
        with mock.patch.object(log_common, "_setting", lambda n, d=None: settings.get(n, d)), \
             mock.patch.object(log_common.requests, "request", side_effect=[reply]):
            return log_common.restore_history()

    def test_uses_the_starting_copy_when_github_has_none_yet(self):
        self.assertIsNone(self.restore(Reply(404)))
        self.assertEqual(count(), 3)

    def test_prefers_the_newer_copy_on_github(self):
        self.assertIsNone(self.restore(Reply(200, database(5))))
        self.assertEqual(count(), 5)

    def test_warns_and_tries_again_when_github_cannot_be_read(self):
        self.assertIn("older copy", self.restore(Reply(500)))
        self.assertEqual(count(), 3)
        self.assertFalse(log_common.HISTORY_MARK.exists())  # so nothing gets uploaded over GitHub's copy
        self.assertIsNone(self.restore(Reply(200, database(5))))
        self.assertEqual((count(), Path("my-data.backup.db").exists()), (5, True))

    def test_leaves_this_computer_alone_without_sync(self):
        Path("my-data.db").write_bytes(gzip.decompress(database(9)))
        self.assertIsNone(self.restore(Reply(200, database(5)), settings={}))
        self.assertEqual(count(), 9)


class SyncedLogsTest(unittest.TestCase):
    def test_every_log_is_copied_to_github(self):
        self.assertEqual(log_common.SYNCED_FILES,
                         {"experiments.json", "pain_log.json", "morning_log.json", "rehab_log.json", "pointer_log.json"})

    def test_morning_entries_without_an_id_merge_by_date(self):
        was = [{"date": "2026-12-01", "soreness": 1}]
        here = [{"date": "2026-12-01", "soreness": 4}]
        there = [*was, {"date": "2026-12-02", "soreness": 2}]
        self.assertEqual(log_common.merge(was, here, there), [*here, there[1]])


class FreshServerRunsTest(unittest.TestCase):
    def test_saved_runs_are_fetched_even_though_older_files_came_with_the_code(self):
        app = load_app_functions()
        tmp = tempfile.TemporaryDirectory()
        old = os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, old)
        newer = json.dumps([{"run_id": "new"}]).encode()

        class Sync:
            enabled = True

            def read_file(self, path):
                return newer if path.endswith("runs_meta.json") else None

            def list_dir(self, path):
                return []

        Path("data/ian").mkdir(parents=True)
        Path("data/ian/runs_meta.json").write_text("[]", encoding="utf-8")
        app["ProfileStore"]("Ian", Sync()).hydrate()
        self.assertEqual(json.loads(Path("data/ian/runs_meta.json").read_text()), [{"run_id": "new"}])

    def test_a_redeploy_that_brings_back_old_files_does_not_hide_a_saved_run(self):
        app = load_app_functions()
        tmp = tempfile.TemporaryDirectory()
        old = os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, old)
        newer = json.dumps([{"run_id": "old"}, {"run_id": "new"}]).encode()

        class Sync:
            enabled = True

            def read_file(self, path):
                return newer if path.endswith("runs_meta.json") else None

            def list_dir(self, path):
                return []

        Path("data/ian").mkdir(parents=True)
        Path("data/ian/runs_meta.json").write_text('[{"run_id": "old"}]', encoding="utf-8")
        Path("data/ian/.pulled").touch()  # left over from before the redeploy
        store = app["ProfileStore"]("Ian", Sync())
        store.hydrate()  # without a refresh the marker makes it skip GitHub
        self.assertEqual(len(json.loads(Path("data/ian/runs_meta.json").read_text())), 1)
        store.hydrate(refresh=True)
        self.assertEqual(len(json.loads(Path("data/ian/runs_meta.json").read_text())), 2)
        store.hydrate(refresh=True)  # already up to date: nothing is replaced
        self.assertEqual(len(json.loads(Path("data/ian/runs_meta.json").read_text())), 2)

    def test_a_refresh_never_replaces_a_copy_that_knows_more_than_github(self):
        app = load_app_functions()
        tmp = tempfile.TemporaryDirectory()
        old = os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, old)

        class Sync:
            enabled = True

            def read_file(self, path):
                return b'[{"run_id": "a"}]' if path.endswith("runs_meta.json") else None

            def list_dir(self, path):
                return []

        Path("data/ian").mkdir(parents=True)
        mine = '[{"run_id": "a"}, {"run_id": "b"}]'
        Path("data/ian/runs_meta.json").write_text(mine, encoding="utf-8")
        app["ProfileStore"]("Ian", Sync()).hydrate(refresh=True)  # e.g. a save that GitHub never received
        self.assertEqual(Path("data/ian/runs_meta.json").read_text(), mine)


if __name__ == "__main__":
    unittest.main()
