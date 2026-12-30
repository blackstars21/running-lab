"""The page on real data (web/real.py and serve.py), against a pretend GitHub held in memory.
"Old app" is app.py's own saving code in a second folder, so both directions are tried. Nothing goes online."""
import base64
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
import log_common  # noqa: E402
import real  # noqa: E402
import serve  # noqa: E402

CONFIG = {"GITHUB_TOKEN": "pretend", "PASSCODE": "open sesame", "GITHUB_REPO": "me/lab", "GITHUB_BRANCH": "data"}
sha = lambda data: hashlib.sha1(data).hexdigest()


class Reply:
    def __init__(self, status, body=b""):
        self.status_code = status
        self.content = body if isinstance(body, bytes) else json.dumps(body).encode()

    def json(self):
        return json.loads(self.content)


class PretendGitHub:
    """One branch: a dict of path to bytes. Answers the calls the app makes."""
    def __init__(self):
        self.files, self.blobs, self.trees, self.commits, self.head = {}, {}, {}, {}, "start"
        self.writes = 0

    def put(self, path, data):
        self.files[path] = data
        self.writes += 1
        self.head = f"head{self.writes}"

    def __call__(self, method, url, params=None, json=None, headers=None, timeout=None):
        path = url.split("/repos/me/lab", 1)[1]
        if path.startswith("/contents/"):
            name = path[len("/contents/"):]
            if method == "PUT":
                self.put(name, base64.b64decode(json["content"]))
                return Reply(200, {})
            if name in self.files:
                data = self.files[name]
                if "raw" in (headers or {}).get("Accept", ""):
                    return Reply(200, data)
                return Reply(200, {"content": base64.b64encode(data).decode(), "sha": sha(data)})
            inside = [{"name": p.rsplit("/", 1)[1], "type": "file", "sha": sha(d)}
                      for p, d in self.files.items() if p.rsplit("/", 1)[0] == name]
            return Reply(200, inside) if inside else Reply(404)
        if path == "/git/ref/heads/data":
            return Reply(200, {"object": {"sha": self.head}})
        if path.startswith("/git/commits/"):
            return Reply(200, {"tree": {"sha": "tree"}})
        if path.startswith("/git/trees/"):
            return Reply(200, {"tree": [{"path": p} for p in self.files]})
        if path == "/git/blobs":
            data = base64.b64decode(json["content"])
            self.blobs[sha(data)] = data
            return Reply(201, {"sha": sha(data)})
        if path == "/git/trees":
            self.trees["new"] = json["tree"]
            return Reply(201, {"sha": "new"})
        if path == "/git/commits":
            return Reply(201, {"sha": "commit"})
        if path == "/git/refs/heads/data":
            for e in self.trees.pop("new"):
                if e["sha"] is None:
                    self.files.pop(e["path"], None)
                else:
                    self.files[e["path"]] = self.blobs[e["sha"]]
            self.writes += 1
            self.head = f"head{self.writes}"
            return Reply(200, {})
        raise AssertionError(f"unexpected call {method} {path}")


def a_run(run_id, day):
    meta = {"run_id": run_id, "file_name": run_id + ".fit", "file_hash": run_id, "start_time_utc": f"2026-12-{day:02d}T23:00:00+00:00",
            "duration_sec": 600.0, "distance_m": 1500.0 + day, "sport": "running"}
    frame = pd.DataFrame({"run_id": [run_id] * 3, "elapsed_sec": [0.0, 1.0, 2.0], "hr": [140.0, 141.0, 142.0]})
    return frame, meta


def packed(run_id, day):
    frame, meta = a_run(run_id, day)
    buf = io.BytesIO()
    frame.to_parquet(buf, index=False)
    return {"meta": meta, "bytes": base64.b64encode(buf.getvalue()).decode()}


class RealData(unittest.TestCase):
    def setUp(self):
        was = os.getcwd()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(os.chdir, was)
        self.github = PretendGitHub()
        patches = [mock.patch.object(requests, "request", self.github),
                   mock.patch.object(log_common, "_setting", log_common._setting),
                   mock.patch.object(real, "REPO", ROOT),
                   mock.patch.object(real.Data, "_start_folder", staticmethod(lambda work: work.mkdir(exist_ok=True)))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        log_common._checked.clear()
        self.data = real.Data(dict(CONFIG), self.tmp / "page")
        (self.tmp / "old").mkdir()

    def old_app(self, work):
        """Do something as the current app would, in its own folder, after it has looked at GitHub."""
        os.chdir(self.tmp / "old")
        try:
            store = self.data.app.ProfileStore("Ian")
            self.assertTrue(self.data.app.follow_github(store))
            return work(store)
        finally:
            os.chdir(self.tmp / "page")

    def on_github(self, name):
        return json.loads(self.github.files["data/ian/" + name])

    def run_ids(self):
        return {m["run_id"] for m in self.on_github("runs_meta.json")}

    def test_runs_added_and_deleted_in_either_app_stay_that_way(self):
        self.old_app(lambda s: s.add_runs([a_run("old1", 1), a_run("old2", 2)]))
        self.data.save("runs", {"items": [packed("page1", 3)]})
        self.assertEqual(self.run_ids(), {"old1", "old2", "page1"})
        self.data.save("delete", {"ids": ["old1"]})
        self.old_app(lambda s: s.add_runs([a_run("old3", 4)]))
        self.assertEqual(self.run_ids(), {"old2", "old3", "page1"})  # old1 did not come back
        self.old_app(lambda s: s.delete_runs({"page1"}))
        self.data.save("meta", {"updates": {"old2": {"treadmill_kmh": 9.0}}})
        self.assertEqual(self.run_ids(), {"old2", "old3"})
        self.assertNotIn("data/ian/runs/page1.parquet", self.github.files)
        self.assertEqual(self.on_github("runs_meta.json")[0]["treadmill_kmh"], 9.0)

    def test_settings_and_calibration_changes_are_combined(self):
        stage = lambda n: {"speed_kmh": n, "hr": 140 + n, "env": "Outdoor"}
        self.old_app(lambda s: s.save_calibration([stage(8)]))
        shown = self.data.app.default_settings()
        self.old_app(lambda s: s.save_settings({**s.load_settings(), "hr_max": 190}))
        # the page was drawn before both, then saves its own change to each
        self.data.save("settings", {"before": shown, "after": {**shown, "hr_rest": 48}})
        self.data.save("calibration", {"before": [], "after": [stage(10)]})
        self.assertEqual((self.on_github("user_settings.json")["hr_max"], self.on_github("user_settings.json")["hr_rest"]), (190, 48))
        self.assertEqual(self.on_github("calibration.json"), [stage(8), stage(10)])
        self.old_app(lambda s: s.save_calibration(s.load_calibration() + [stage(12)]))
        self.assertEqual(self.on_github("calibration.json"), [stage(8), stage(10), stage(12)])
        self.data.save("calibration", {"before": [stage(8), stage(10)], "after": [stage(10)]})  # removes one
        self.assertEqual(self.on_github("calibration.json"), [stage(10), stage(12)])

    def test_log_entries_from_both_are_kept(self):
        entry = lambda i: {"id": i, "date": "2026-12-20", "pain": 1}
        self.data.save("log", {"log": "pain", "before": [], "after": [entry("a")]})
        self.github.put("data/ian/pain_log.json", json.dumps([entry("a"), entry("b")]).encode())  # the old app adds b
        out = self.data.save("log", {"log": "pain", "before": [entry("a")], "after": [entry("a"), entry("c")]})
        self.assertEqual({e["id"] for e in self.on_github("pain_log.json")}, {"a", "b", "c"})
        self.assertEqual(out["message"], "Synced to GitHub.")

    def test_history_changed_elsewhere_is_not_written_over(self):
        import gzip
        first, second = b"SQLite format 3\0one", b"SQLite format 3\0two"
        self.github.put("history/my-data.db.gz", gzip.compress(first))
        self.data.file("history.db")
        self.data.refresh(now=True)
        seen = self.data.history_version()
        self.github.put("history/my-data.db.gz", gzip.compress(second))
        with self.assertRaises(real.Refused):
            self.data.save("history", {"version": seen, "bytes": base64.b64encode(first).decode()})
        self.assertEqual(gzip.decompress(self.github.files["history/my-data.db.gz"]), second)
        self.assertEqual(self.data.file("history.db"), second)
        self.data.save("history", {"version": self.data.history_version(), "bytes": base64.b64encode(first).decode()})
        self.assertEqual(gzip.decompress(self.github.files["history/my-data.db.gz"]), first)

    def test_saving_without_the_passcode_is_refused(self):
        self.old_app(lambda s: s.add_runs([a_run("old1", 1)]))
        server = ThreadingHTTPServer(("127.0.0.1", 0), None)
        port = server.server_address[1]
        server.RequestHandlerClass = partial(serve.Quiet, data=self.data, port=port)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{port}/"

        def post(headers):
            body = json.dumps({"ids": ["old1"]}).encode()
            try:
                return urlopen(Request(base + "api/save/delete", body, headers, method="POST")).status
            except HTTPError as exc:
                return exc.code

        before = self.github.writes
        self.data.checked = 0.0  # as after the 15 seconds a look is trusted for
        with mock.patch("time.sleep"):
            self.assertEqual([post({}), post({"X-Passcode": "wrong"})], [401, 401])
            self.data.config["PASSCODE"] = ""  # no passcode set: nothing can be saved
            self.assertEqual(post({"X-Passcode": ""}), 401)
        self.assertEqual(self.github.writes, before)
        # viewing needs no passcode, and no made-up file is ever served beside real data
        self.assertIn(b"old1", urlopen(base + "sample/ian/runs_meta.json").read())
        self.assertNotIn(b"pretend", urlopen(base + "mode.js").read())
        with self.assertRaises(HTTPError):
            urlopen(base + "sample/ian/history.db")
        with self.assertRaises(HTTPError):  # another website's name pointed at this computer
            urlopen(Request(base + "mode.js", headers={"Host": "evil.example"}))
        self.data.config["PASSCODE"] = "open sesame"
        self.assertEqual(post({"X-Passcode": "open%20sesame"}), 200)
        self.assertEqual(self.run_ids(), set())

    def test_read_only_sends_nothing(self):
        real.only_reading()  # undone by the patch of requests.request
        with self.assertRaises(requests.ConnectionError):
            requests.request("PUT", "https://api.github.com/repos/me/lab/contents/x", json={})
        self.assertEqual(self.github.writes, 0)


if __name__ == "__main__":
    unittest.main()
