"""Tests that a failed or half-finished restore can never cost a stored run. A stand-in plays GitHub."""
import json
import os
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from tests.test_tcx import load_app_functions


def card(run_id: str, day: int) -> dict:
    return {"run_id": run_id, "file_name": f"{run_id}.fit", "file_hash": run_id, "duration_sec": 1800.0,
            "distance_m": 5000.0, "start_time_utc": f"2026-11-{day:02d}T22:00:00+00:00", "is_indoor": False}


class Cloud:
    """GitHub, with `broken` paths that can't be read just now."""
    enabled = True

    def __init__(self, files: dict, broken=()):
        self.files, self.broken, self.commits, self.read_failed = files, set(broken), [], False

    def read_file(self, path):
        if path in self.broken:
            self.read_failed = True
            return None
        return self.files.get(path)

    def list_dir(self, path):
        return [p.rsplit("/", 1)[1] for p in self.files if p.startswith(path + "/")]

    def commit(self, changes, message):
        self.commits.append(changes)
        self.files.update(changes)
        return True, "Synced to GitHub"


class RunStorageTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        old = os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, old)
        self.app = load_app_functions()
        self.points = pd.DataFrame({"time": pd.to_datetime(["2026-11-05T22:00:00Z"], utc=True), "hr": [140.0]})
        self.points.to_parquet("one.parquet")
        raw = Path("one.parquet").read_bytes()
        self.meta_path = "data/ian/runs_meta.json"
        self.files = {self.meta_path: json.dumps([card("a", 1), card("b", 2)]).encode(),
                      "data/ian/runs/a.parquet": raw, "data/ian/runs/b.parquet": raw}

    def store(self, cloud):
        return self.app["ProfileStore"]("Ian", cloud)

    def ids(self, raw):
        return [m["run_id"] for m in json.loads(raw)]

    def test_a_run_that_did_not_download_stays_in_the_list_when_another_is_added(self):
        store = self.store(Cloud(self.files, broken=["data/ian/runs/b.parquet"]))
        store.hydrate(refresh=True)
        store.add_runs([(self.points, card("c", 5))])
        self.assertEqual(self.ids(Path(self.meta_path).read_bytes()), ["a", "b", "c"])
        self.assertIn("b", self.ids(self.files[self.meta_path]))

    def test_an_edit_made_while_github_is_down_is_sent_later_not_undone(self):
        for restart in (False, True):
            with self.subTest(restart=restart):
                cloud = Cloud(dict(self.files))
                store = self.store(cloud)
                store.hydrate(refresh=True)
                cloud.broken.add(self.meta_path)
                store.update_meta({"a": {"name": "renamed"}}, "Edit")
                cloud.broken.clear()
                if restart:
                    store.hydrate(refresh=True)
                else:
                    store.add_runs([(self.points, card("c", 5))])
                for raw in (cloud.files[self.meta_path], Path(self.meta_path).read_bytes()):
                    self.assertEqual({m["run_id"]: m.get("name") for m in json.loads(raw)}["a"], "renamed")

    def test_an_unsent_edit_survives_new_runs_from_another_device(self):
        cloud = Cloud(self.files)
        store = self.store(cloud)
        store.hydrate(refresh=True)
        cloud.broken.add(self.meta_path)
        store.update_meta({"a": {"name": "renamed"}}, "Edit")
        cloud.broken.clear()
        self.files[self.meta_path] = json.dumps([card("a", 1), card("b", 2), card("d", 6)]).encode()
        store.hydrate(refresh=True)
        listed = {m["run_id"]: m.get("name") for m in json.loads(self.files[self.meta_path])}
        self.assertEqual(listed, {"a": "renamed", "b": None, "d": None})

    def test_a_run_that_did_not_download_is_fetched_next_time(self):
        cloud = Cloud(self.files, broken=["data/ian/runs/b.parquet"])
        store = self.store(cloud)
        store.hydrate(refresh=True)
        self.assertEqual(len(store.load_meta()), 1)
        cloud.broken.clear()
        store.hydrate(refresh=True)
        self.assertEqual(len(store.load_meta()), 2)

    def test_nothing_is_uploaded_over_calibration_that_could_not_be_read(self):
        path = "data/ian/calibration.json"
        self.files[path] = b'[{"stage": 1}, {"stage": 2}]'
        store = self.store(Cloud(self.files, broken=[path]))
        store.hydrate(refresh=True)
        message = store.save_calibration([{"stage": 3}])
        self.assertEqual(self.files[path], b'[{"stage": 1}, {"stage": 2}]')
        self.assertNotIn("Synced", message)

    def test_a_first_save_to_an_empty_github_still_works(self):
        cloud = Cloud({})
        store = self.store(cloud)
        store.hydrate(refresh=True)
        self.assertEqual(store.add_runs([(self.points, card("a", 1))]), "Synced to GitHub")

    def test_a_damaged_run_list_is_never_replaced_by_a_short_one(self):
        cloud = Cloud({})
        cloud.enabled = False
        store = self.store(cloud)
        Path(self.meta_path).write_text('[{"run_id": "a"', encoding="utf-8")
        with self.assertRaises(ValueError):
            store.add_runs([(self.points, card("c", 5))])
        self.assertEqual(Path(self.meta_path).read_text(), '[{"run_id": "a"')

    def test_two_devices_each_adding_a_run_keep_both(self):
        cloud = Cloud(self.files)
        store = self.store(cloud)
        store.hydrate(refresh=True)
        other = json.loads(self.files[self.meta_path]) + [card("phone", 4)]  # saved from the other device meanwhile
        self.files[self.meta_path] = json.dumps(other).encode()
        store.add_runs([(self.points, card("c", 5))])
        self.assertEqual(self.ids(self.files[self.meta_path]), ["a", "b", "phone", "c"])
        store.delete_runs({"a"})
        self.assertEqual(self.ids(self.files[self.meta_path]), ["b", "phone", "c"])

    def unsent(self):
        """A device holding run "c", which GitHub refused."""
        cloud = Cloud(self.files)
        store = self.store(cloud)
        store.hydrate(refresh=True)
        working = cloud.commit
        cloud.commit = lambda changes, message: (False, "GitHub offline")
        self.assertEqual(store.add_runs([(self.points, card("c", 5))]), "GitHub offline")
        self.assertNotIn("c", self.ids(self.files[self.meta_path]))
        cloud.commit = working
        return store

    def test_a_run_that_did_not_upload_is_sent_at_the_next_start(self):
        self.unsent().hydrate(refresh=True)
        self.assertIn("c", self.ids(self.files[self.meta_path]))
        self.assertIn("data/ian/runs/c.parquet", self.files)

    def test_pulling_again_keeps_and_sends_a_run_that_did_not_upload(self):
        store = self.unsent()
        store.force_pull()
        self.assertEqual([m["run_id"] for m in store.load_meta()], ["a", "b", "c"])
        self.assertIn("data/ian/runs/c.parquet", self.files)

    def test_an_unsent_run_survives_when_the_other_device_added_one(self):
        store = self.unsent()
        other = json.loads(self.files[self.meta_path]) + [card("phone", 4)]
        self.files[self.meta_path] = json.dumps(other).encode()
        store.hydrate(refresh=True)
        self.assertEqual(self.ids(self.files[self.meta_path]), ["a", "b", "phone", "c"])

    def test_a_damaged_list_with_an_unsent_run_is_repaired_from_github(self):
        store = self.unsent()
        Path(self.meta_path).write_text('[{"run_id": "a"', encoding="utf-8")
        store.hydrate(refresh=True)
        self.assertEqual([m["run_id"] for m in store.load_meta()], ["a", "b"])

    def test_a_damaged_list_on_github_does_not_replace_the_one_here(self):
        store = self.unsent()
        self.files[self.meta_path] = b'[{"run_id": "a"'
        store.hydrate(refresh=True)
        self.assertEqual([m["run_id"] for m in store.load_meta()], ["a", "b", "c"])


if __name__ == "__main__":
    unittest.main()
