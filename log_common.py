"""Shared by the log pages in pages/: saving, loading and page set-up."""
from __future__ import annotations

import base64
import gzip
import json
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
import streamlit as st

import ui
from nav import render_nav

# exercises the physio prescribed, shown in the rehab log and the coach prompt
PHYSIO_EXERCISES = ("Tibialis raises", "Bent-knee calf raises", "Calf raises",
                    "Resistance band ankle turning inwards")
SYNCED_FILES = {"experiments.json", "pain_log.json", "morning_log.json", "rehab_log.json", "pointer_log.json"}  # copied to GitHub
RECHECK_SECONDS = 60  # how long a log read from GitHub is trusted before asking again
_checked: dict[str, float] = {}

HISTORY = Path("my-data.db")                  # the dashboard's history, never committed
HISTORY_SEED = Path("seed/history.db.gz")     # starting copy that a private repo may ship
HISTORY_COPY = "history/my-data.db.gz"        # newest copy, on the data branch
HISTORY_MARK = Path(".history_pulled")        # this computer has checked GitHub's copy


def end_date(card: dict) -> date:
    """Last day of a started experiment card."""
    return date.fromisoformat(card["started"]) + timedelta(weeks=card["weeks"], days=-1)


def data_branch() -> str:
    # not "main": every save there would restart the hosted app
    return _setting("GITHUB_BRANCH", "data")


def _setting(name: str, default: str | None = None) -> str | None:
    try:
        return st.secrets.get(name, default)
    except FileNotFoundError:
        return default


def _github(method: str, path: Path, timeout: float = 20, **kw):
    """One call about one file, using the same secrets as the main app. None if sync isn't set up."""
    token, repo = _setting("GITHUB_TOKEN"), _setting("GITHUB_REPO")
    if not token or not repo:
        return None
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    headers.update(kw.pop("headers", {}))
    return requests.request(method, f"https://api.github.com/repos/{repo}/contents/{path.as_posix()}",
                            headers=headers, timeout=timeout, **kw)


def _key(entry: dict) -> str:
    return entry.get("id") or entry["date"]  # the morning check has one entry per date


def merge(base: list[dict], local: list[dict], remote: list[dict]) -> list[dict]:
    """Combine this device's entries with GitHub's, so neither side overwrites the other.

    `base` is what both sides held at the last sync. A card changed, added or deleted here
    since then stays that way; every other card follows GitHub.
    """
    was, here, there = ({_key(e): e for e in entries} for entries in (base, local, remote))
    out = []
    for key in dict.fromkeys([*there, *here]):
        entry = here.get(key) if here.get(key) != was.get(key) else there.get(key)
        if entry is not None:
            out.append(entry)
    return out


def _base_path(path: Path) -> Path:
    return path.with_suffix(".base.json")  # GitHub's copy as of the last sync


def _remote(path: Path) -> tuple[list[dict], str | None] | None:
    """GitHub's entries and their version. None if sync isn't set up; raises if unsure."""
    r = _github("GET", path, params={"ref": data_branch()})
    if r is None:
        return None
    if r.status_code == 404:
        return [], None
    if r.status_code != 200:
        raise OSError(f"GitHub error ({r.status_code})")
    return json.loads(base64.b64decode(r.json()["content"]).decode("utf-8")), r.json()["sha"]


def _combined(path: Path, remote: list[dict]) -> list[dict]:
    if not path.exists():
        return remote
    base = _base_path(path)
    local = json.loads(path.read_text(encoding="utf-8"))
    if base.exists():
        was = json.loads(base.read_text(encoding="utf-8"))
    else:  # never synced: a card that wasn't started here must not undo what happened on GitHub
        shared = {_key(e) for e in remote}
        was = [e for e in local if _key(e) in shared and not e.get("started")]
    return merge(was, local, remote)


def pull(path: Path) -> None:
    """Bring in changes made on other devices. Offline, the copy here is used as it is."""
    try:
        found = _remote(path)
    except (requests.RequestException, OSError):
        if path.exists():
            return
        raise OSError("GitHub can't be reached")  # an empty list here could overwrite GitHub's cards later
    if found is None:
        return
    remote, sha = found
    if sha:
        save_log(path, _combined(path, remote))
        save_log(_base_path(path), remote)
    if path.exists() and json.loads(path.read_text(encoding="utf-8")) != remote:
        push(path)  # a change that didn't upload earlier


def push(path: Path) -> str:
    """Combine a saved log with GitHub's copy and upload it. Returns a short note for the user."""
    try:
        found = _remote(path)
        if found is None:
            return "Saved on this device (GitHub sync isn't set up)."
        remote, sha = found
        entries = _combined(path, remote) if sha else json.loads(path.read_text(encoding="utf-8"))
        body = {"message": f"Update {path.name}", "branch": data_branch(),
                "content": base64.b64encode(json.dumps(entries, indent=2).encode("utf-8")).decode("ascii")}
        if sha:
            body["sha"] = sha
        new = _github("PUT", path, json=body)
    except requests.RequestException:
        return "Saved on this device. GitHub is unreachable."
    except OSError as exc:
        return f"Saved on this device. {exc}."
    if new.status_code in (200, 201):
        save_log(path, entries)  # only now: a failed upload must leave this device as it was
        save_log(_base_path(path), entries)
        return "Synced to GitHub."
    return f"Saved on this device. GitHub error ({new.status_code})."


def _unpack(data: bytes) -> None:
    tmp = HISTORY.with_suffix(".new.db")
    tmp.write_bytes(gzip.decompress(data))
    tmp.replace(HISTORY)


def restore_history() -> str | None:
    """Put the dashboard's history in place on a new server. Returns a warning if GitHub couldn't be read."""
    if HISTORY.exists() and HISTORY_MARK.exists():
        return None
    try:
        r = _github("GET", Path(HISTORY_COPY), params={"ref": data_branch()},
                    headers={"Accept": "application/vnd.github.raw+json"}, timeout=90)
    except requests.RequestException:
        r, status = None, 0
    else:
        status = None if r is None else r.status_code  # None: sync isn't set up
    if status == 200:
        if HISTORY.exists():
            HISTORY.replace("my-data.backup.db")  # never throw away what was here
        _unpack(r.content)
    elif not HISTORY.exists() and HISTORY_SEED.exists():
        _unpack(HISTORY_SEED.read_bytes())
    if status in (200, 404):
        HISTORY_MARK.touch()
    if status in (None, 200, 404):
        return None
    return ("Your newest history couldn't be read from GitHub, so this may be an older copy. "
            "Check the GitHub token, then reload.")


def today() -> date:
    return datetime.now(ZoneInfo("Asia/Singapore")).date()


def load_log(path: Path) -> list[dict]:
    """All entries. A damaged file raises, so it is never silently overwritten."""
    if path.name in SYNCED_FILES:
        last = _checked.get(str(path.resolve()))
        if last is None or time.monotonic() - last > RECHECK_SECONDS or not path.exists():
            pull(path)
            _checked[str(path.resolve())] = time.monotonic()
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def save_log(path: Path, entries: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(entries, indent=2), encoding="utf-8")
    tmp.replace(path)  # a crash part-way never leaves a half-written log


def start_page(title: str, icon: str) -> None:
    """Page set-up for the Log page: look, history restore, title, the App · Log switch, and any saved-message."""
    st.set_page_config(page_title=title, page_icon=icon, layout="centered")
    ui.style()
    warning = restore_history()
    if warning:
        st.warning(warning)
    ui.title(title)
    render_nav(title)
    with st.container():  # always drawn, so a message coming or going can't reset the tabs below it
        if "log_flash" in st.session_state:
            st.success(st.session_state.pop("log_flash"))


def date_box(label: str, key: str, submit_key: str) -> date:
    """Date picker that starts on today. The date on screen is the date saved, even if midnight passes before Save."""
    started = f"{key}_started"  # the day the picker was last set to today
    if key not in st.session_state or (st.session_state.get(started) != today() and not st.session_state.get(submit_key)):
        st.session_state[key] = st.session_state[started] = today()
    return st.date_input(label, key=key)


def load_entries(path: Path) -> list[dict] | None:
    """The saved entries of one log, or None (after telling the user) if the file can't be read."""
    try:
        return load_log(path)
    except (OSError, ValueError):
        st.error(f"The log file ({path}) can't be read. Nothing has been changed.")
        return None


def save_and_refresh(path: Path, entries: list[dict], message: str = "Saved.") -> None:
    save_log(path, entries)
    if path.name in SYNCED_FILES:
        message = f"{message} {push(path)}"
    st.session_state["log_flash"] = message
    st.session_state["_log_tab"] = path.stem.removesuffix("_log").capitalize()  # stay on the tab you saved from
    st.rerun()


def delete_box(path: Path, entries: list[dict], key: str, label) -> None:
    """Lets a wrong entry be removed. `key` names the field that identifies an entry."""
    with st.expander("Delete a wrong entry"):
        by_key = {e[key]: label(e) for e in reversed(entries)}
        # a fixed key keeps your choice even if the list changes before you press Delete
        chosen = st.selectbox("Entry", list(by_key), format_func=by_key.get, key=f"delete_{path.stem}")
        if st.button("Delete this entry", key=f"delete_go_{path.stem}"):
            save_and_refresh(path, [e for e in entries if e[key] != chosen], "Deleted.")
