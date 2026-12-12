"""Tests for syncing a log to GitHub, using a stand-in so nothing goes online."""
import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import log_common


class Reply:
    def __init__(self, status, entries=None, sha="old"):
        self.status_code, self.entries, self.sha = status, entries or [], sha

    def json(self):
        return {"sha": self.sha, "content": base64.b64encode(json.dumps(self.entries).encode()).decode()}


class SyncTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "experiments.json"
        settings = {"GITHUB_TOKEN": "made-up", "GITHUB_REPO": "someone/somewhere"}
        patcher = mock.patch.object(log_common, "_setting", lambda n, d=None: settings.get(n, d))
        patcher.start()
        self.addCleanup(patcher.stop)

    def push(self, remote):
        """Push with GitHub holding `remote`; returns (note, what was uploaded)."""
        with mock.patch.object(log_common.requests, "request",
                               side_effect=[Reply(200, remote), Reply(200)]) as call:
            note = log_common.push(self.path)
        sent = call.call_args.kwargs["json"]
        self.assertEqual(sent["sha"], "old")
        return note, json.loads(base64.b64decode(sent["content"]))

    def test_saving_updates_the_copy_on_github(self):
        log_common.save_log(self.path, [{"id": "1"}])
        self.assertEqual(self.push([]), ("Synced to GitHub.", [{"id": "1"}]))

    def test_an_older_copy_does_not_wipe_cards_from_another_device(self):
        log_common.save_log(self.path, [{"id": "a"}])
        self.push([])                                                   # this device synced card a
        log_common.save_log(self.path, [{"id": "a"}, {"id": "c"}])      # then adds c while GitHub gained b
        _, sent = self.push([{"id": "a"}, {"id": "b"}])
        self.assertEqual([e["id"] for e in sent], ["a", "b", "c"])

    def test_starting_and_deleting_survive_the_merge(self):
        old = [{"id": "a", "started": None}, {"id": "b", "started": None}]
        here = [{"id": "a", "started": "2026-12-01"}]                   # a started and b deleted here
        self.assertEqual(log_common.merge(old, here, old), here)
        self.assertEqual(log_common.merge(old, old, here), here)        # or on the other device

    def test_first_sync_does_not_undo_a_start_made_elsewhere(self):
        log_common.save_log(self.path, [{"id": "a", "started": None}])   # no record of an earlier sync
        newer = [{"id": "a", "started": "2026-12-01"}]
        with mock.patch.object(log_common.requests, "request", return_value=Reply(200, newer)):
            self.assertEqual(log_common.load_log(self.path), newer)

    def test_a_failed_upload_is_sent_on_the_next_visit(self):
        log_common.save_log(self.path, [{"id": "a"}])
        self.push([])
        log_common.save_log(self.path, [{"id": "a"}, {"id": "b"}])       # saved while upload failed
        replies = [Reply(200, [{"id": "a"}]), Reply(200, [{"id": "a"}]), Reply(200)]
        with mock.patch.object(log_common.requests, "request", side_effect=replies) as call:
            log_common.load_log(self.path)
        sent = json.loads(base64.b64decode(call.call_args.kwargs["json"]["content"]))
        self.assertEqual(sent, [{"id": "a"}, {"id": "b"}])

    def test_a_failed_upload_leaves_this_device_as_it_was(self):
        log_common.save_log(self.path, [{"id": "mine"}])
        with mock.patch.object(log_common.requests, "request",
                               side_effect=[Reply(200, [{"id": "phone"}]), Reply(500)]):
            log_common.push(self.path)
        self.assertEqual(json.loads(self.path.read_text()), [{"id": "mine"}])

    def test_missing_file_is_fetched_back(self):
        with mock.patch.object(log_common.requests, "request", return_value=Reply(200, [{"id": "9"}])):
            self.assertEqual(log_common.load_log(self.path), [{"id": "9"}])

    def test_offline_keeps_the_copy_on_this_device(self):
        log_common.save_log(self.path, [{"id": "1"}])
        with mock.patch.object(log_common.requests, "request", side_effect=log_common.requests.ConnectionError):
            self.assertEqual(log_common.load_log(self.path), [{"id": "1"}])
            self.assertIn("unreachable", log_common.push(self.path))

    def test_github_error_does_not_look_like_an_empty_log(self):
        with mock.patch.object(log_common.requests, "request", return_value=Reply(500)):
            with self.assertRaises(OSError):
                log_common.load_log(self.path)
        self.assertFalse(os.path.exists(self.path))


if __name__ == "__main__":
    unittest.main()
