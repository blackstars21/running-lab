"""The page on your real data. Reads and saves the same GitHub `data` branch as the current app, using the
app's own code, so both save the same way. The token and passcode come from a file outside this folder
and never reach the page. Everything it keeps on this computer is in ~/running-lab-local, so the files in
this folder are never changed."""
import base64
import hmac
import io
import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path
from urllib.parse import unquote

import requests

REPO = Path(__file__).resolve().parents[1]
SECRETS = Path.home() / "running-lab-secrets.env"
WORK = Path.home() / "running-lab-local"
LOGS = {"morning": "morning_log.json", "pain": "pain_log.json", "rehab": "rehab_log.json",
        "experiments": "experiments.json", "pointers": "pointer_log.json"}
CHECK_SECONDS = 15  # how long a look at GitHub is trusted while only viewing


class Refused(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def read_secrets(path: Path = SECRETS) -> dict:
    out = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, eq, value = line.partition("=")
            if eq:
                out[name.strip()] = value.strip().strip("\"'")
    return out


def settings() -> dict:
    """What the server needs, or an empty token if the secrets file isn't filled in."""
    found = read_secrets()
    return {"GITHUB_TOKEN": found.get("GITHUB_TOKEN", ""),
            "PASSCODE": os.environ.get("RUNNING_LAB_PASSCODE") or found.get("PASSCODE", ""),
            "GITHUB_REPO": "blackstars21/running-lab",
            "GITHUB_BRANCH": os.environ.get("RUNNING_LAB_BRANCH") or "data"}


def load_app():
    """app.py's functions, without starting the Streamlit page."""
    import types
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    source = (REPO / "app.py").read_text(encoding="utf-8")
    body, call, _ = source.rpartition("\nmain()")
    if not call:
        raise RuntimeError("app.py no longer ends in main()")
    module = types.ModuleType("running_lab_app")
    module.__file__ = str(REPO / "app.py")
    sys.modules[module.__name__] = module
    exec(compile(body, module.__file__, "exec"), module.__dict__)
    return module


def only_reading() -> None:
    """For checking: every call that would change GitHub is refused before it is sent."""
    send = requests.request

    def guarded(method, url, **kw):
        if method.upper() != "GET":
            raise requests.ConnectionError("read-only: nothing is sent to GitHub")
        return send(method, url, **kw)

    requests.request = guarded


class Data:
    def __init__(self, config: dict, work: Path | None = None, app=None):
        if work is None:  # a test branch gets its own folder, so nothing from it can reach the real data
            branch = config["GITHUB_BRANCH"]
            work = WORK if branch == "data" else WORK.with_name(f"{WORK.name}-{branch}")
        self.config = config
        self.lock = threading.RLock()  # the app's code works on shared files, so one request at a time
        self.checked = 0.0
        self.fresh = False
        self._start_folder(work)
        os.chdir(work)  # the app's paths are relative: data/, my-data.db
        self.app = app or load_app()
        import log_common
        self.logs = log_common
        get = lambda name, default=None: config.get(name, default)
        self.app.secret = get
        log_common._setting = get
        log_common.restore_history()
        self.store = self.app.ProfileStore(self.app.OWNER)
        self.refresh(now=True)

    @staticmethod
    def _start_folder(work: Path) -> None:
        """The first time, start from the copies in this folder, as the hosted app does. Logs are not copied:
        the app would upload entries it finds only here."""
        folder = work / "data" / "ian"
        if not folder.exists():
            (folder / "runs").mkdir(parents=True)
            source = REPO / "data" / "ian"
            for name in ("runs_meta.json", "user_settings.json", "calibration.json"):
                if (source / name).exists():
                    shutil.copyfile(source / name, folder / name)
            for run in (source / "runs").glob("*.parquet"):
                shutil.copyfile(run, folder / "runs" / run.name)
        seed = work / "seed" / "history.db.gz"
        if not seed.exists() and (REPO / "seed" / "history.db.gz").exists():
            seed.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / "seed" / "history.db.gz", seed)

    def refresh(self, now: bool = False) -> bool:
        with self.lock:
            if now or not self.fresh or time.monotonic() - self.checked > CHECK_SECONDS:
                self.fresh = self.app.follow_github(self.store)
                self.checked = time.monotonic()
            return self.fresh

    def history_version(self) -> str:
        try:
            return json.loads((self.store.dir / ".seen").read_text(encoding="utf-8")).get("history") or ""
        except (OSError, ValueError):
            return ""

    def state(self) -> dict:
        """What the page needs before it draws: the logs, and a warning if GitHub couldn't be read."""
        with self.lock:
            warning = "" if self.refresh() else "GitHub couldn't be read, so this may be an older copy. Saving may fail."
            logs = {}
            for key, name in LOGS.items():
                try:
                    logs[key] = self.logs.load_log(Path("data/ian") / name)
                except (OSError, ValueError):
                    logs[key] = None  # the page says it can't be read, and saves nothing over it
                    warning = warning or f"{name} couldn't be read."
            return {"logs": logs, "warning": warning}

    def file(self, name: str) -> bytes | None:
        with self.lock:
            self.refresh()
            if name == "history.db":
                path = self.app.DB_PATH
            elif name in ("runs_meta.json", "user_settings.json", "calibration.json"):
                path = self.store.dir / name
            elif name.startswith("runs/") and name.endswith(".parquet"):
                path = self.store.runs_dir / Path(name).name
            else:
                return None
            return path.read_bytes() if path.exists() else None

    def check_passcode(self, given: str) -> None:
        wanted = self.config.get("PASSCODE", "")
        if not wanted or not hmac.compare_digest(unquote(given or "").encode(), wanted.encode()):
            time.sleep(1)  # slows guessing
            raise Refused(401, "Wrong or missing passcode. Nothing was changed.")

    def save(self, what: str, body: dict) -> dict:
        with self.lock:
            if not self.refresh(now=True):
                raise Refused(503, "GitHub couldn't be read, so nothing was changed. Try again.")
            handler = getattr(self, "save_" + what, None)
            if handler is None:
                raise Refused(404, "Unknown save.")
            out = handler(body)
            self.checked = 0.0  # look again after our own change
            return out

    def save_log(self, body: dict) -> dict:
        path = Path("data/ian") / LOGS[body["log"]]
        self.logs.pull(path)
        now = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        # what this page changed since it read the log, on top of what is there now
        entries = self.logs.merge(body["before"], body["after"], now)
        self.logs.save_log(path, entries)
        message = self.logs.push(path)
        return {"message": message, "entries": json.loads(path.read_text(encoding="utf-8"))}

    def save_runs(self, body: dict) -> dict:
        import pandas as pd
        items = []
        for item in body["items"]:
            run_id = item["meta"]["run_id"]
            if Path(run_id).name != run_id:
                raise Refused(400, "Bad run name.")
            items.append((pd.read_parquet(io.BytesIO(base64.b64decode(item["bytes"]))), item["meta"]))
        return {"message": self.store.add_runs(items)}

    def save_delete(self, body: dict) -> dict:
        known = {m["run_id"] for m in self.store._index()}
        return {"message": self.store.delete_runs(set(body["ids"]) & known)}

    def save_meta(self, body: dict) -> dict:
        return {"message": self.store.update_meta(body["updates"], "Run details")}

    def save_settings(self, body: dict) -> dict:
        now = self.store.load_settings()
        now.update({k: v for k, v in body["after"].items() if k in now and body["before"].get(k) != v})
        return {"message": self.store.save_settings(now)}

    def save_calibration(self, body: dict) -> dict:
        before, after = body["before"], body["after"]
        now = self.store.load_calibration()
        points = [p for p in now if p in after or p not in before]  # drop what was removed on this page
        points += [p for p in after if p not in before and p not in points]
        return {"message": self.store.save_calibration(points)}

    def save_history(self, body: dict) -> dict:
        if body.get("version", "") != self.history_version():
            raise Refused(409, "The history changed in the other app. Reload this page, then import again.")
        raw = base64.b64decode(body["bytes"])
        if not raw.startswith(b"SQLite format 3\0"):
            raise Refused(400, "That is not a history database.")
        tmp = self.app.DB_PATH.with_suffix(".new.db")
        tmp.write_bytes(raw)
        tmp.replace(self.app.DB_PATH)
        result = self.app.backup_history()
        return {"message": result[1] if result else "Saved on this device (GitHub sync isn't set up)."}
