"""
HR ↔ Pace Lab
=============
Heart-rate-guided pacing for two runners training in Singapore heat.

What it does
------------
* Ingests .fit / .tcx / .gpx files (Garmin, COROS, Apple Watch exports, Strava).
* Cleans the signal (cardiac-lag alignment, GPS dropout + hill + HR-spike rejection,
  steady-state binning) and learns each runner's HR-vs-speed relationship.
* Separates "fitness" from "day effects": the slope (bpm per km/h) is learned from
  pace changes *within* each run, and each run gets its own intercept. Heat, sleep
  and fatigue therefore shift the intercept instead of corrupting the slope, and
  recent runs count more than old ones.
* Optionally pulls the weather for every outdoor run (Open-Meteo, no key needed) and
  measures the runner's personal heat cost in bpm per °C of dew point.
* Turns all of that into a pace planner, training-zone paces, fitness trends,
  a calibration lab for step tests, and a copy-paste prompt for an AI coach.

Storage
-------
data/<profile>/runs/<run_id>.parquet   one file per run (immutable)
data/<profile>/runs_meta.json          run index (+ weather)
data/<profile>/user_settings.json
data/<profile>/calibration.json

Optional GitHub persistence (st.secrets):
    GITHUB_TOKEN   fine-grained token with "Contents: read & write" on the repo
    GITHUB_REPO    "owner/repo"
    GITHUB_BRANCH  use a dedicated branch such as "data", so saving workouts does not
                   redeploy the app (Streamlit Cloud redeploys when the app's branch changes)
    APP_TZ         optional, defaults to "Asia/Singapore"
Every save goes out as ONE atomic commit (Git Data API). On a cold start the app
pulls the data branch, so data survives container restarts.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import html
import io
import json
import math
import re
import shutil
import sqlite3
import tempfile
import xml.etree.ElementTree as ET
import zipfile
import zlib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
from plotly.subplots import make_subplots
from scipy import stats
from scipy.optimize import isotonic_regression

from log_common import HISTORY_COPY, HISTORY_MARK, PHYSIO_EXERCISES, load_log, restore_history
from nav import render_nav, render_today

try:
    import fitdecode
except ImportError:  # pragma: no cover - surfaced in the UI instead
    fitdecode = None


# ===========================================================================
# Constants & profile configuration
# ===========================================================================
PROFILES: dict[str, dict[str, Any]] = {
    "Ian": {"slug": "ian", "default_hr_max": 196, "default_hr_rest": 52},
}
OWNER = "Ian"  # single-user app
SLUG_TO_NAME = {v["slug"]: k for k, v in PROFILES.items()}

DATA_ROOT = Path("data")
DB_PATH = Path("my-data.db")  # dashboard history, never committed
PRIOR_SLOPE = 10.0         # bpm per km/h, typical aerobic HR–speed slope
PRIOR_STRENGTH = 25.0      # how much within-run evidence it takes to overrule the prior
MODEL_LOOKBACK_DAYS = 180  # runs older than this never enter the planner model
MAX_UPLOAD_MB = 60
SG_LATLON = (1.3521, 103.8198)

RAW_COLS = [
    "run_id", "file_name", "run_date", "time", "elapsed_sec",
    "distance_m", "altitude_m", "hr", "speed_ms", "cadence_spm",
    "watts", "lat", "lon",
]

MODEL_LABELS = {
    1: "Smart Linear: within-run slope + recency-weighted baseline (recommended)",
    2: "Quadratic: curves upward near threshold",
    3: "Isotonic: shape-free and monotonic (needs lots of data)",
    4: "Linear + Cardiac Drift: speed and time-in-run",
}

COLORS = {
    "accent": "#ECEAE4",
    "hr": "#F0624D",
    "pace": "#5BB5E8",
    "cal": "#B79CF2",
    "warn": "#F2B84B",
    "outdoor": "#F29B4B",
    "indoor": "#5BB5E8",
    "muted": "#8D98A3",
}


def default_settings(profile_name: str) -> dict:
    p = PROFILES[profile_name]
    return {
        "hr_max": p["default_hr_max"],
        "hr_rest": p["default_hr_rest"],
        "cutoff_pace_sec": 390,          # 6:30 /km outdoor GPS reliability floor
        "fastest_pace_sec": 150,         # 2:30 /km sanity cap
        "hr_lag_sec": 25,                # cardiac kinetics lag
        "bin_sec": 15,                   # steady-state smoothing bin
        "half_life_days": 21,            # how quickly old runs fade from "current fitness"
        "model_order": 1,
        "filter_dropouts": True,
        "weight_settled": True,
        "exclude_hills": True,
        "min_cadence_spm": 130,
        "manual_heat_offset_bpm": 10.0,  # used only when calibration lacks one environment
    }


def secret(name: str, default: Any = None) -> Any:
    try:
        return st.secrets.get(name, default)
    except Exception:
        return default


def app_tz() -> str:
    return str(secret("APP_TZ", "Asia/Singapore"))


# ===========================================================================
# Formatting helpers
# ===========================================================================
esc = html.escape


def sec_to_pace_str(sec_per_km: float | None) -> str:
    if sec_per_km is None or not np.isfinite(sec_per_km) or sec_per_km <= 0:
        return "--:--"
    total = int(round(sec_per_km))
    return f"{total // 60}:{total % 60:02d}"


def sec_to_hms_str(total_sec: float | None) -> str:
    if total_sec is None or not np.isfinite(total_sec) or total_sec < 0:
        return "--:--"
    s = int(round(total_sec))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h > 0 else f"{m}:{sec:02d}"


def speed_kmh_to_pace_sec(speed_kmh: float | None) -> float:
    if speed_kmh is None or not np.isfinite(speed_kmh) or speed_kmh <= 0:
        return np.nan
    return 3600.0 / speed_kmh


def pace_sec_to_speed_kmh(pace_sec: float | None) -> float:
    if pace_sec is None or not np.isfinite(pace_sec) or pace_sec <= 0:
        return np.nan
    return 3600.0 / pace_sec


def kmh_to_pace_str(v: float | None) -> str:
    return sec_to_pace_str(speed_kmh_to_pace_sec(v)) if v is not None else "--:--"


def fmt_num(v: Any, fmt: str = ".1f", none: str = "—") -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return none
    return format(f, fmt) if np.isfinite(f) else none


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    phi1, phi2 = np.radians(lat1), np.radians(lat2)
    dphi = np.radians(lat2 - lat1)
    dlmb = np.radians(lon2 - lon1)
    a = np.sin(dphi / 2.0) ** 2 + np.cos(phi1) * np.cos(phi2) * np.sin(dlmb / 2.0) ** 2
    return 2.0 * r * np.arctan2(np.sqrt(a), np.sqrt(1.0 - a))


def local_date_str(ts_utc: pd.Timestamp | str) -> str:
    """Calendar date in the runner's timezone. A 6:30am SG run is still 'today', not yesterday in UTC."""
    ts = pd.Timestamp(ts_utc)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    return ts.tz_convert(app_tz()).strftime("%Y-%m-%d")


def dew_point_label(dp: float | None) -> str:
    if dp is None or not np.isfinite(dp):
        return "—"
    if dp < 16:
        return "Comfortable"
    if dp < 20:
        return "Sticky"
    if dp < 23:
        return "Oppressive"
    return "Severe"


def elevation_gain_m(alt: pd.Series, threshold: float = 2.0) -> float:
    """Hysteresis gain: only counts climbs once they exceed `threshold` metres (rejects barometer noise)."""
    a = alt.dropna().to_numpy(dtype=float)
    if a.size < 2:
        return 0.0
    gain, ref = 0.0, a[0]
    for v in a[1:]:
        if v - ref >= threshold:
            gain += v - ref
            ref = v
        elif v < ref:
            ref = v
    return float(gain)


# ===========================================================================
# GitHub persistence (atomic multi-file commits via the Git Data API)
# ===========================================================================
class GitHubSync:
    API = "https://api.github.com"

    def __init__(self) -> None:
        self.token = secret("GITHUB_TOKEN")
        self.repo = secret("GITHUB_REPO")
        self.branch = secret("GITHUB_BRANCH", "data")

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.repo)

    def _req(self, method: str, path: str, *, timeout: float = 20, headers: dict | None = None, **kw):
        hdrs = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        hdrs.update(headers or {})
        return requests.request(method, f"{self.API}/repos/{self.repo}{path}", headers=hdrs, timeout=timeout, **kw)

    def read_file(self, path: str) -> bytes | None:
        try:
            r = self._req("GET", f"/contents/{path}", params={"ref": self.branch},
                          headers={"Accept": "application/vnd.github.raw+json"}, timeout=60)
            return r.content if r.status_code == 200 else None
        except requests.RequestException:
            return None

    def list_dir(self, path: str) -> list[str]:
        try:
            r = self._req("GET", f"/contents/{path}", params={"ref": self.branch})
        except requests.RequestException:
            return []
        if r.status_code != 200:
            return []
        data = r.json()
        return [d["name"] for d in data if d.get("type") == "file"] if isinstance(data, list) else []

    def _head_sha(self) -> str | None:
        r = self._req("GET", f"/git/ref/heads/{self.branch}")
        if r.status_code == 200:
            return r.json()["object"]["sha"]
        if r.status_code != 404:
            return None
        # The data branch does not exist yet, so create it from the default branch.
        repo = self._req("GET", "")
        if repo.status_code != 200:
            return None
        default = repo.json().get("default_branch", "main")
        base = self._req("GET", f"/git/ref/heads/{default}")
        if base.status_code != 200:
            return None
        sha = base.json()["object"]["sha"]
        created = self._req("POST", "/git/refs", json={"ref": f"refs/heads/{self.branch}", "sha": sha})
        return sha if created.status_code in (200, 201) else None

    def commit(self, changes: dict[str, bytes | None], message: str) -> tuple[bool, str]:
        """Write/delete many files in ONE commit. `None` value = delete."""
        if not self.enabled:
            return False, "Saved on this device"
        if not changes:
            return True, "Nothing to sync"
        try:
            for _attempt in range(3):
                head = self._head_sha()
                if not head:
                    return False, "GitHub branch unavailable (check token/repo)"
                c = self._req("GET", f"/git/commits/{head}")
                if c.status_code != 200:
                    return False, f"GitHub error ({c.status_code})"
                base_tree = c.json()["tree"]["sha"]

                existing: set[str] = set()
                if any(v is None for v in changes.values()):
                    t = self._req("GET", f"/git/trees/{base_tree}", params={"recursive": "1"}, timeout=40)
                    if t.status_code == 200:
                        existing = {e["path"] for e in t.json().get("tree", [])}

                entries = []
                for path, data in changes.items():
                    if data is None:
                        if path in existing:
                            entries.append({"path": path, "mode": "100644", "type": "blob", "sha": None})
                        continue
                    b = self._req("POST", "/git/blobs", timeout=90,
                                  json={"content": base64.b64encode(data).decode("ascii"), "encoding": "base64"})
                    if b.status_code not in (200, 201):
                        return False, f"GitHub upload error ({b.status_code})"
                    entries.append({"path": path, "mode": "100644", "type": "blob", "sha": b.json()["sha"]})
                if not entries:
                    return True, "Nothing to sync"

                tr = self._req("POST", "/git/trees", json={"base_tree": base_tree, "tree": entries}, timeout=60)
                if tr.status_code not in (200, 201):
                    return False, f"GitHub tree error ({tr.status_code})"
                cm = self._req("POST", "/git/commits",
                               json={"message": message, "tree": tr.json()["sha"], "parents": [head]})
                if cm.status_code not in (200, 201):
                    return False, f"GitHub commit error ({cm.status_code})"
                up = self._req("PATCH", f"/git/refs/heads/{self.branch}", json={"sha": cm.json()["sha"], "force": False})
                if up.status_code == 200:
                    return True, "Synced to GitHub"
                if up.status_code != 422:  # 422 = someone else pushed first, so retry on the new head
                    return False, f"GitHub ref error ({up.status_code})"
            return False, "GitHub busy, saved on this device"
        except requests.RequestException as exc:
            return False, f"GitHub offline ({type(exc).__name__}), saved on this device"


# ===========================================================================
# Per-profile storage
# ===========================================================================
@st.cache_data(max_entries=600, show_spinner=False)
def _read_run_parquet(path_str: str, mtime_ns: int) -> pd.DataFrame:
    df = pd.read_parquet(path_str)
    df["time"] = pd.to_datetime(df["time"], utc=True)
    return df


class ProfileStore:
    def __init__(self, profile_name: str, gh: GitHubSync | None = None) -> None:
        self.name = profile_name
        self.slug = PROFILES[profile_name]["slug"]
        self.gh = gh or GitHubSync()
        self.dir = DATA_ROOT / self.slug
        self.runs_dir = self.dir / "runs"
        self.meta_path = self.dir / "runs_meta.json"
        self.settings_path = self.dir / "user_settings.json"
        self.cal_path = self.dir / "calibration.json"
        self.runs_dir.mkdir(parents=True, exist_ok=True)

    # ---------- paths ----------
    @staticmethod
    def repo_path(p: Path) -> str:
        return p.as_posix()

    def run_path(self, run_id: str) -> Path:
        return self.runs_dir / f"{run_id}.parquet"

    def version(self) -> int:
        """Changes whenever the run index changes, which busts every downstream cache."""
        return self.meta_path.stat().st_mtime_ns if self.meta_path.exists() else 0

    # ---------- cold start / migration ----------
    def hydrate(self, refresh: bool = False) -> str | None:
        """Pull this profile from GitHub when the container is fresh, or always when refresh is set (once per app
        start). A redeploy can put older copies of the data files back on disk without clearing the marker, so
        GitHub's copy must win at start-up. Then migrate any legacy single-parquet store."""
        note = None
        mark = self.dir / ".pulled"
        if refresh and self.gh.enabled and self.meta_path.exists():
            # this device is already up to date (or ahead) if it knows every run GitHub knows: leave it alone
            raw = self.gh.read_file(self.repo_path(self.meta_path))
            try:
                remote_ids = {m["run_id"] for m in json.loads(raw)} if raw else set()
                local_ids = {m["run_id"] for m in json.loads(self.meta_path.read_text(encoding="utf-8"))}
                if remote_ids <= local_ids:
                    refresh = False
                    mark.touch()
            except (ValueError, KeyError, TypeError):
                pass
        if self.gh.enabled and (refresh or not (self.meta_path.exists() and mark.exists())):
            pulled = 0
            for p in (self.meta_path, self.settings_path, self.cal_path):
                raw = self.gh.read_file(self.repo_path(p))
                if raw is not None:
                    p.write_bytes(raw)
                    pulled += 1
            for fname in self.gh.list_dir(self.repo_path(self.runs_dir)):
                if fname.endswith(".parquet") and not (self.runs_dir / fname).exists():
                    raw = self.gh.read_file(self.repo_path(self.runs_dir / fname))
                    if raw is not None:
                        (self.runs_dir / fname).write_bytes(raw)
                        pulled += 1
            if not any(self.runs_dir.glob("*.parquet")):
                for legacy in self._legacy_candidates():
                    for p in legacy:
                        if not p.exists():
                            raw = self.gh.read_file(self.repo_path(p))
                            if raw is not None:
                                p.parent.mkdir(parents=True, exist_ok=True)
                                p.write_bytes(raw)
            if pulled:
                mark.touch()
                note = f"Restored {pulled} file(s) from GitHub"
        migrated = self._migrate_legacy()
        return migrated or note

    def _legacy_candidates(self) -> list[tuple[Path, Path, Path]]:
        c = [(self.dir / "trackpoints.parquet", self.dir / "runs_meta.json", self.dir / "user_settings.json")]
        if self.slug == "ian":  # the original app stored Ian's data at the root
            c.append((DATA_ROOT / "trackpoints.parquet", DATA_ROOT / "runs_meta.json", DATA_ROOT / "user_settings.json"))
        return c

    def _migrate_legacy(self) -> str | None:
        if any(self.runs_dir.glob("*.parquet")):
            return None
        for pq_p, meta_p, settings_p in self._legacy_candidates():
            if not pq_p.exists():
                continue
            try:
                df = pd.read_parquet(pq_p)
            except Exception:
                continue
            if df.empty or "run_id" not in df.columns:
                continue
            df["time"] = pd.to_datetime(df["time"], utc=True)
            changes: dict[str, bytes] = {}
            for rid, grp in df.groupby("run_id", sort=False):
                buf = io.BytesIO()
                grp.reset_index(drop=True).to_parquet(buf, index=False)
                self.run_path(str(rid)).write_bytes(buf.getvalue())
                changes[self.repo_path(self.run_path(str(rid)))] = buf.getvalue()
            if meta_p.exists() and meta_p != self.meta_path:
                self.meta_path.write_bytes(meta_p.read_bytes())
            if settings_p.exists() and settings_p != self.settings_path and not self.settings_path.exists():
                self.settings_path.write_bytes(settings_p.read_bytes())
            if self.meta_path.exists():
                changes[self.repo_path(self.meta_path)] = self.meta_path.read_bytes()
            self.gh.commit(changes, f"Migrate {self.name} to per-run storage")
            return f"Upgraded {df['run_id'].nunique()} stored run(s) to the new per-run format"
        return None

    # ---------- reads ----------
    def load_meta(self) -> list[dict]:
        if not self.meta_path.exists():
            return []
        try:
            meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
        except Exception:
            return []
        out = []
        for m in meta if isinstance(meta, list) else []:
            if not self.run_path(m.get("run_id", "")).exists():
                continue
            m = dict(m)
            if m.get("start_time_utc"):
                m["run_date"] = local_date_str(m["start_time_utc"])  # fixes legacy UTC dates
            if "is_indoor" not in m:
                # Legacy records predate the flag: derive it from the stored GPS track.
                try:
                    pts = pd.read_parquet(self.run_path(m["run_id"]), columns=["lat", "lon"])
                    m["is_indoor"] = bool(pts["lat"].isna().all() or pts["lon"].isna().all())
                    fix = pts.dropna()
                    if not m.get("is_indoor") and not fix.empty:
                        m.setdefault("start_lat", round(float(fix["lat"].iloc[0]), 4))
                        m.setdefault("start_lon", round(float(fix["lon"].iloc[0]), 4))
                except Exception:
                    m["is_indoor"] = None  # unknown: shown with a neutral icon, not as outdoor
            out.append(m)
        out.sort(key=lambda m: m.get("start_time_utc", ""))
        return out

    def load_run(self, run_id: str) -> pd.DataFrame:
        p = self.run_path(run_id)
        if not p.exists():
            return pd.DataFrame(columns=RAW_COLS)
        return _read_run_parquet(str(p), p.stat().st_mtime_ns)

    def load_settings(self) -> dict:
        d = default_settings(self.name)
        if self.settings_path.exists():
            try:
                saved = json.loads(self.settings_path.read_text(encoding="utf-8"))
                d.update({k: v for k, v in saved.items() if k in d})
            except Exception:
                pass
        return d

    def load_calibration(self) -> list[dict]:
        if self.cal_path.exists():
            try:
                data = json.loads(self.cal_path.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    return data
            except Exception:
                pass
        return []

    # ---------- writes ----------
    def _write_json(self, path: Path, obj: Any) -> bytes:
        raw = json.dumps(obj, indent=2, default=str).encode("utf-8")
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(raw)
        tmp.replace(path)  # atomic on POSIX, so a crash never leaves half-written JSON
        return raw

    def add_runs(self, items: list[tuple[pd.DataFrame, dict]]) -> str:
        meta = self.load_meta()
        changes: dict[str, bytes | None] = {}
        for df, m in items:
            if find_duplicate(m, meta):  # checked here too, so no caller can store a run twice
                continue
            buf = io.BytesIO()
            df.to_parquet(buf, index=False)
            self.run_path(m["run_id"]).write_bytes(buf.getvalue())
            changes[self.repo_path(self.run_path(m["run_id"]))] = buf.getvalue()
            meta.append(m)
        if not changes:
            return "Nothing new to add"
        added = len(changes)
        meta.sort(key=lambda x: x["start_time_utc"])
        changes[self.repo_path(self.meta_path)] = self._write_json(self.meta_path, meta)
        ok, msg = self.gh.commit(changes, f"Add {added} run(s) for {self.name}")
        return msg

    def update_meta(self, updates: dict[str, dict], message: str) -> str:
        meta = self.load_meta()
        for m in meta:
            if m["run_id"] in updates:
                m.update(updates[m["run_id"]])
        raw = self._write_json(self.meta_path, meta)
        ok, msg = self.gh.commit({self.repo_path(self.meta_path): raw}, message)
        return msg

    def delete_runs(self, run_ids: set[str]) -> str:
        meta = [m for m in self.load_meta() if m["run_id"] not in run_ids]
        changes: dict[str, bytes | None] = {}
        for rid in run_ids:
            p = self.run_path(rid)
            if p.exists():
                p.unlink()
            changes[self.repo_path(p)] = None
        changes[self.repo_path(self.meta_path)] = self._write_json(self.meta_path, meta)
        ok, msg = self.gh.commit(changes, f"Delete {len(run_ids)} run(s) for {self.name}")
        return msg

    def save_settings(self, settings: dict) -> str:
        raw = self._write_json(self.settings_path, settings)
        ok, msg = self.gh.commit({self.repo_path(self.settings_path): raw}, f"Settings ({self.name})")
        return msg

    def save_calibration(self, points: list[dict]) -> str:
        raw = self._write_json(self.cal_path, points)
        ok, msg = self.gh.commit({self.repo_path(self.cal_path): raw}, f"Calibration ({self.name})")
        return msg

    def force_pull(self) -> str:
        """Discard the local cache and re-download from GitHub."""
        if not self.gh.enabled:
            return "GitHub sync isn't configured"
        if self.gh.read_file(self.repo_path(self.meta_path)) is None:
            return "No data found on GitHub for this runner. Kept this device's copy."
        if self.meta_path.exists():
            self.meta_path.unlink()
        (self.dir / ".pulled").unlink(missing_ok=True)
        for p in self.runs_dir.glob("*.parquet"):
            p.unlink()
        return self.hydrate() or "Pulled from GitHub (no remote data found)"


# ===========================================================================
# Workout file parsing (FIT / TCX / GPX)
# ===========================================================================
def _f(text: str | None) -> float:
    if text is None:
        return np.nan
    try:
        return float(text)
    except ValueError:
        return np.nan


def _finalize_parsed_df(df: pd.DataFrame, file_name: str, file_hash: str, sport: str | None = None) -> tuple[pd.DataFrame, dict]:
    for col in ["hr", "distance_m", "altitude_m", "lat", "lon", "speed_ms", "cadence_raw", "watts"]:
        if col not in df.columns:
            df[col] = np.nan
        df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)

    df["time"] = pd.to_datetime(df["time"], utc=True, errors="coerce")
    df = df.dropna(subset=["time"]).sort_values("time").drop_duplicates(subset=["time"]).reset_index(drop=True)
    if len(df) < 20:
        raise ValueError("too few data points (is this a workout file?)")

    dt = df["time"].diff().dt.total_seconds().fillna(1.0).clip(lower=0.2)
    df["elapsed_sec"] = (df["time"] - df["time"].iloc[0]).dt.total_seconds()

    n = len(df)
    has_gps = df["lat"].notna().sum() > 0.2 * n
    has_dist = df["distance_m"].notna().sum() > 0.2 * n and float(np.nanmax(df["distance_m"].to_numpy())) > 50.0

    if has_dist:
        dist = df["distance_m"].ffill().fillna(0.0).cummax()
        # Devices often repeat a distance value between updates. Treat short repeats as gaps, but keep
        # real stops (long flat stretches) flat instead of smearing them into fake slow running.
        changed = dist.where(dist.diff().fillna(1.0) > 0.0)
        changed.iloc[0] = dist.iloc[0]
        dist_i = changed.interpolate(limit=5, limit_area="inside").ffill()
        df["distance_m"] = dist_i
        dd = dist_i.diff().fillna(0.0).clip(lower=0.0)
    elif has_gps:
        lat = df["lat"].interpolate(limit_area="inside")
        lon = df["lon"].interpolate(limit_area="inside")
        step = pd.Series(haversine_m(lat.shift(1), lon.shift(1), lat, lon), index=df.index).fillna(0.0)
        step = step.where(step / dt < 12.0, 0.0)  # GPS teleports
        dd = step
        df["distance_m"] = step.cumsum()
    else:
        dd = pd.Series(np.nan, index=df.index)
        df["distance_m"] = np.nan

    derived_spd = (dd / dt).rolling(5, min_periods=1, center=True).mean()
    valid_spd = df["speed_ms"].dropna()
    valid_spd = valid_spd[valid_spd > 0.5]
    valid_der = derived_spd.dropna()
    valid_der = valid_der[valid_der > 0.5]
    if valid_spd.empty:
        df["speed_ms"] = derived_spd
    elif not valid_der.empty:
        ratio = valid_spd.median() / valid_der.median()
        if ratio > 1.8 or ratio < 0.55:  # COROS / Strava indoor FIT speed-unit bug
            df["speed_ms"] = derived_spd

    valid_cad = df["cadence_raw"].dropna()
    valid_cad = valid_cad[valid_cad > 0]
    df["cadence_spm"] = df["cadence_raw"] * 2.0 if (not valid_cad.empty and valid_cad.median() < 115) else df["cadence_raw"]

    run_start = df["time"].iloc[0]
    run_id = f"{run_start.strftime('%Y%m%dT%H%M%SZ')}_{file_hash[:8]}"
    df["run_id"] = run_id
    df["file_name"] = file_name
    df["run_date"] = local_date_str(run_start)

    dist_valid = df["distance_m"].dropna()
    hr_valid = df["hr"].dropna()
    hr_valid = hr_valid[(hr_valid > 30) & (hr_valid < 240)]
    first_fix = df[["lat", "lon"]].dropna()
    meta = {
        "run_id": run_id,
        "file_hash": file_hash,
        "file_name": file_name,
        "sport": (sport or "running").lower(),
        "start_time_utc": run_start.isoformat(),
        "run_date": local_date_str(run_start),
        "duration_sec": round(float(df["elapsed_sec"].iloc[-1]), 1),
        "distance_m": round(float(dist_valid.iloc[-1]), 1) if not dist_valid.empty else 0.0,
        "raw_points": int(n),
        "is_indoor": not has_gps,
        "avg_hr": round(float(hr_valid.mean()), 1) if not hr_valid.empty else None,
        "max_hr": int(hr_valid.max()) if not hr_valid.empty else None,
        "elev_gain_m": round(elevation_gain_m(df["altitude_m"]), 1) if df["altitude_m"].notna().any() else None,
        "start_lat": round(float(first_fix["lat"].iloc[0]), 4) if not first_fix.empty else None,
        "start_lon": round(float(first_fix["lon"].iloc[0]), 4) if not first_fix.empty else None,
        "weather": None,
    }
    return df[RAW_COLS].copy(), meta


def parse_fit_bytes(raw_bytes: bytes, file_name: str) -> tuple[pd.DataFrame, dict]:
    if fitdecode is None:
        raise ValueError("FIT support needs the `fitdecode` package (add it to requirements.txt)")
    file_hash = hashlib.sha256(raw_bytes).hexdigest()[:16]
    semi = 180.0 / (2 ** 31)
    rows, sport = [], None

    def val(frame, *names):
        for nm in names:
            if frame.has_field(nm):
                v = frame.get_value(nm)
                if v is not None:
                    return v
        return None

    with fitdecode.FitReader(io.BytesIO(raw_bytes)) as fit:
        for frame in fit:
            if not isinstance(frame, fitdecode.FitDataMessage):
                continue
            if frame.name == "session" and sport is None:
                s = val(frame, "sport")
                sport = str(s) if s is not None else None
                continue
            if frame.name != "record":
                continue
            ts = val(frame, "timestamp")
            if ts is None:
                continue
            cad = val(frame, "cadence")
            frac = val(frame, "fractional_cadence")
            lat_s, lon_s = val(frame, "position_lat"), val(frame, "position_long")
            rows.append({
                "time": ts,
                "hr": val(frame, "heart_rate"),
                "distance_m": val(frame, "distance"),
                "altitude_m": val(frame, "enhanced_altitude", "altitude"),
                "lat": float(lat_s) * semi if lat_s is not None else np.nan,
                "lon": float(lon_s) * semi if lon_s is not None else np.nan,
                "speed_ms": val(frame, "enhanced_speed", "speed"),
                "cadence_raw": (float(cad) + float(frac or 0.0)) if cad is not None else np.nan,
                "watts": val(frame, "power"),
            })
    if not rows:
        raise ValueError("no workout records in this FIT file")
    return _finalize_parsed_df(pd.DataFrame(rows), file_name, file_hash, sport)


def parse_workout_bytes(raw_bytes: bytes, file_name: str) -> tuple[pd.DataFrame, dict]:
    if len(raw_bytes) > MAX_UPLOAD_MB * 1024 * 1024:
        raise ValueError(f"file larger than {MAX_UPLOAD_MB} MB")
    if raw_bytes[:2] == b"\x1f\x8b":  # gzip: Strava exports many activities as .fit.gz / .tcx.gz
        limit = MAX_UPLOAD_MB * 1024 * 1024
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(raw_bytes)) as zf:
                raw_bytes = zf.read(limit + 1)  # stop early rather than unpack a huge file
        except (OSError, EOFError, zlib.error) as exc:
            raise ValueError(f"damaged compressed file ({exc})") from exc
        if len(raw_bytes) > limit:
            raise ValueError(f"file larger than {MAX_UPLOAD_MB} MB once unpacked")
        if file_name.lower().endswith(".gz"):
            return parse_workout_bytes(raw_bytes, file_name[:-3])
    if file_name.lower().endswith(".fit") or (len(raw_bytes) >= 12 and raw_bytes[8:12] == b".FIT"):
        return parse_fit_bytes(raw_bytes, file_name)

    # Strava's TCX files start with blank spaces, which the XML reader rejects.
    text = raw_bytes.decode("utf-8", errors="ignore").lstrip("﻿ \t\r\n")
    text = re.sub(r'\sxmlns(:\w+)?="[^"]+"', "", text)
    text = re.sub(r'\s\w+:schemaLocation="[^"]+"', "", text)
    text = re.sub(r'\sxsi:type="[^"]*"', "", text)  # in Strava TCX files; unreadable once xmlns is gone
    text = re.sub(r"<(/?)\w+:", r"<\1", text)
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"unsupported or corrupted file ({exc})") from exc

    file_hash = hashlib.sha256(raw_bytes).hexdigest()[:16]
    is_gpx = root.tag.lower().endswith("gpx") or bool(root.findall(".//trkpt"))
    rows, sport = [], None

    if is_gpx:
        t = root.findtext(".//trk/type")
        sport = t if t else None
        for tp in root.iter("trkpt"):
            t_str = tp.findtext("time")
            if not t_str:
                continue
            rows.append({
                "time": t_str,
                "hr": _f(tp.findtext(".//hr")),
                "altitude_m": _f(tp.findtext("ele")),
                "lat": _f(tp.attrib.get("lat")),
                "lon": _f(tp.attrib.get("lon")),
                "speed_ms": _f(tp.findtext(".//speed")),
                "cadence_raw": _f(tp.findtext(".//cad")),
                "watts": _f(tp.findtext(".//PowerInWatts") or tp.findtext(".//power") or tp.findtext(".//watts")),
            })
    else:
        act = root.find(".//Activity")
        sport = act.attrib.get("Sport") if act is not None else None
        for tp in root.iter("Trackpoint"):
            t_str = tp.findtext("Time")
            if not t_str:
                continue
            rows.append({
                "time": t_str,
                "hr": _f(tp.findtext("HeartRateBpm/Value")),
                "distance_m": _f(tp.findtext("DistanceMeters")),
                "altitude_m": _f(tp.findtext("AltitudeMeters")),
                "lat": _f(tp.findtext("Position/LatitudeDegrees")),
                "lon": _f(tp.findtext("Position/LongitudeDegrees")),
                "speed_ms": _f(tp.findtext(".//Speed")),
                "cadence_raw": _f(tp.findtext(".//RunCadence") or tp.findtext("Cadence")),
                "watts": _f(tp.findtext(".//Watts")),
            })
    if not rows:
        raise ValueError("no trackpoints found")
    return _finalize_parsed_df(pd.DataFrame(rows), file_name, file_hash, sport)


def find_duplicate(meta: dict, existing: list[dict]) -> dict | None:
    """Same file, OR the same run exported twice (e.g. a FIT from the watch plus a TCX from Strava)."""
    t0 = pd.Timestamp(meta["start_time_utc"])
    for m in existing:
        if m.get("file_hash") == meta["file_hash"]:
            return m
        try:
            dt = abs((pd.Timestamp(m["start_time_utc"]) - t0).total_seconds())
        except Exception:
            continue
        dur = max(meta["duration_sec"], 1.0)
        if dt <= 90 and abs(m["duration_sec"] - meta["duration_sec"]) / dur < 0.15:
            return m
    return None


def weekly_running_distance(runs: list[dict]) -> pd.DataFrame:
    """Km and number of runs per week (Monday start, Singapore dates). Walks are left out.

    Weeks without a run between the first and latest run show as 0.
    """
    kept = [m for m in runs if m.get("sport") != "walking"]
    if not kept:
        return pd.DataFrame(columns=["week_start", "km", "runs"])
    day = pd.to_datetime([local_date_str(m["start_time_utc"]) for m in kept])
    table = pd.DataFrame({"week_start": day - pd.to_timedelta(day.weekday, unit="D"),
                          "km": [m["distance_m"] / 1000 for m in kept]})
    weeks = table.groupby("week_start")["km"].agg(km="sum", runs="size")
    every_week = pd.date_range(weeks.index.min(), weeks.index.max(), freq="7D", name="week_start")
    out = weeks.reindex(every_week, fill_value=0).reset_index()
    out["week_start"] = out["week_start"].dt.strftime("%Y-%m-%d")
    return out


def long_run_progress(runs: list[dict]) -> pd.DataFrame:
    """Longest run (by distance) per week, Monday start, Singapore dates. Walks are left out.

    change_pct compares it with the longest of the previous 4 weeks. It is blank for weeks
    without a run, and when there is nothing to compare with.
    """
    cols = ["week_start", "km", "minutes", "change_pct"]
    kept = [m for m in runs if m.get("sport") != "walking"]
    if not kept:
        return pd.DataFrame(columns=cols)
    day = pd.to_datetime([local_date_str(m["start_time_utc"]) for m in kept])
    table = pd.DataFrame({"week_start": day - pd.to_timedelta(day.weekday, unit="D"),
                          "km": [m["distance_m"] / 1000 for m in kept],
                          "minutes": [m["duration_sec"] / 60 for m in kept]})
    longest = table.sort_values("km").groupby("week_start").last()
    every_week = pd.date_range(longest.index.min(), longest.index.max(), freq="7D", name="week_start")
    out = longest.reindex(every_week, fill_value=0)
    best_before = out["km"].shift().rolling(4, min_periods=1).max()
    out["change_pct"] = ((out["km"] / best_before - 1) * 100).where((out["km"] > 0) & (best_before > 0))
    out = out.reset_index()
    out["week_start"] = out["week_start"].dt.strftime("%Y-%m-%d")
    return out[cols]


def heart_rate_drift(df: pd.DataFrame) -> float | None:
    """How much speed per heartbeat falls from the first half of a run to the second, in %.

    Skips the first 5 minutes and anything slower than 11:00 min/km (walking, stops).
    None if under 15 minutes of running with heart rate is left. Meant for steady runs.
    """
    d = df[["time", "hr", "speed_ms"]].dropna().sort_values("time")
    if d.empty:
        return None
    seconds = (d["time"] - df["time"].min()).dt.total_seconds()
    d = d.assign(second=seconds.astype(int))[(seconds >= 300) & (d["speed_ms"] >= 1000 / 660) & (d["hr"] > 0)]
    d = d.groupby("second")[["hr", "speed_ms"]].mean()  # one row per second of running
    if len(d) < 15 * 60:
        return None
    half = len(d) // 2
    first, second = (part["speed_ms"].mean() / part["hr"].mean() for part in (d.iloc[:half], d.iloc[half:]))
    return float((first - second) / first * 100)


def drift_reading(drift: float, speed_cv: float | None = None) -> str:
    """Plain-English reading of heart-rate drift (%). Under 5% is the usual 'well coupled' mark."""
    if speed_cv is not None and speed_cv > 0.12:
        return "Pace varied a lot (intervals, hills or stops), so drift says little about this run."
    if drift < 3:
        return "Very little drift: pace and heart rate stayed well matched."
    if drift <= 5:
        return "Normal drift for a run of this length."
    if drift <= 10:
        return "Above 5%: heart rate rose against pace. Heat, heavy legs or too fast a start can cause this."
    return "Large drift. Check for heat, dehydration, a late surge or a heart-rate sensor problem."


def running_speed_cv(df: pd.DataFrame) -> float | None:
    """Spread of speed (standard deviation / mean) over the running after the first 5 minutes."""
    d = df[["time", "speed_ms"]].dropna().sort_values("time")
    if d.empty:
        return None
    seconds = (d["time"] - df["time"].min()).dt.total_seconds()
    v = d.loc[(seconds >= 300) & (d["speed_ms"] >= 1000 / 660), "speed_ms"]
    return float(v.std() / v.mean()) if len(v) > 60 and v.mean() > 0 else None


def _steady_cadence(df: pd.DataFrame) -> pd.DataFrame | None:
    """One row per second of running: first 5 minutes, walking pace and readings below 140
    steps per minute left out. None if under 15 minutes is left."""
    d = df[["time", "cadence_spm", "speed_ms"]].dropna().sort_values("time")
    if d.empty:
        return None
    seconds = (d["time"] - df["time"].min()).dt.total_seconds()
    d = d.assign(second=seconds.astype(int))[
        (seconds >= 300) & (d["speed_ms"] >= 1000 / 660) & (d["cadence_spm"] >= 140)]
    d = d.groupby("second")[["cadence_spm", "speed_ms"]].mean()
    return d if len(d) >= 15 * 60 else None


def cadence_fade(df: pd.DataFrame) -> dict | None:
    """Steps per minute lost from the first half of a run to the second (negative = cadence rose).

    Also returns the speed change in %, since slowing down lowers cadence too.
    None if there is not enough running (see _steady_cadence).
    """
    d = _steady_cadence(df)
    if d is None:
        return None
    half = len(d) // 2
    first, second = d.iloc[:half].mean(), d.iloc[half:].mean()
    return {"fade_spm": float(first["cadence_spm"] - second["cadence_spm"]),
            "speed_change_pct": float((second["speed_ms"] / first["speed_ms"] - 1) * 100)}


def cadence_thirds(df: pd.DataFrame) -> dict | None:
    """Average cadence in the first and last third of the running in one run, and the speed change."""
    d = _steady_cadence(df)
    if d is None:
        return None
    third = len(d) // 3
    first, last = d.iloc[:third].mean(), d.iloc[-third:].mean()
    return {"first_spm": float(first["cadence_spm"]), "last_spm": float(last["cadence_spm"]),
            "speed_change_pct": float((last["speed_ms"] / first["speed_ms"] - 1) * 100)}


def long_runs(runs: list[dict]) -> list[dict]:
    """The longest run of each week (Monday start, Singapore dates), oldest first. Walks left out."""
    longest: dict = {}
    for m in runs:
        if m.get("sport") == "walking":
            continue
        day = pd.Timestamp(local_date_str(m["start_time_utc"]))
        week = day - pd.Timedelta(days=day.weekday())
        if week not in longest or m["distance_m"] > longest[week]["distance_m"]:
            longest[week] = m
    return [longest[week] for week in sorted(longest)]


def read_strava_export(folder: str | Path) -> tuple[list[tuple[pd.DataFrame, dict]], dict[str, list[str]]]:
    """Read the runs in an unzipped Strava export. Only reads: nothing is saved.

    Returns (runs oldest first, notes), where notes lists what was left out and why.
    """
    folder = Path(folder)
    index = pd.read_csv(folder / "activities.csv", encoding="utf-8-sig")
    runs: list[tuple[pd.DataFrame, dict]] = []
    seen: list[dict] = []
    notes: dict[str, list[str]] = {"not_a_run": [], "no_file": [], "duplicate": [], "failed": []}
    for _, row in index.iterrows():
        label = f"{row['Activity Date']} ({row['Activity Type']})"
        if "run" not in str(row["Activity Type"]).lower():
            notes["not_a_run"].append(label)
            continue
        name = row["Filename"]
        if not isinstance(name, str) or not (folder / name).is_file():
            notes["no_file"].append(label)
            continue
        try:
            df, meta = parse_workout_bytes((folder / name).read_bytes(), Path(name).name)
        except Exception as exc:
            notes["failed"].append(f"{label}: {exc}")
            continue
        if find_duplicate(meta, seen):
            notes["duplicate"].append(label)
            continue
        seen.append(meta)
        runs.append((df, meta))
    runs.sort(key=lambda r: r[1]["start_time_utc"])
    return runs, notes


# ===========================================================================
# Lifting log parsing (Hevy CSV export)
# ===========================================================================
HEVY_REQUIRED_COLS = ("title", "start_time", "exercise_title", "set_index", "set_type",
                      "weight_kg", "reps", "distance_km", "duration_seconds", "rpe")


def parse_hevy_csv(raw_bytes: bytes) -> pd.DataFrame:
    """Hevy export -> one row per set, oldest workout first. Blank numbers stay blank, not zero."""
    try:
        df = pd.read_csv(io.BytesIO(raw_bytes), encoding="utf-8-sig")
    except Exception as exc:
        raise ValueError(f"not a readable CSV file ({exc})") from exc
    missing = [c for c in HEVY_REQUIRED_COLS if c not in df.columns]
    if missing:
        raise ValueError(f"not a Hevy export (missing columns: {', '.join(missing)})")

    # Hevy writes times like "8 Dec 2026, 18:17", already in the lifter's local time.
    start = pd.to_datetime(df["start_time"], format="%d %b %Y, %H:%M", errors="coerce")
    if start.isna().any():
        raise ValueError(f"unrecognised date: {df.loc[start.isna(), 'start_time'].iloc[0]!r}")
    df["start_time"] = start
    df["date"] = start.dt.strftime("%Y-%m-%d")
    for col in ("weight_kg", "reps", "distance_km", "duration_seconds", "rpe"):
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.drop_duplicates(subset=["start_time", "exercise_title", "set_index"])
    return df.sort_values("start_time", kind="stable").reset_index(drop=True)


def estimate_1rm(sets: pd.DataFrame) -> pd.Series:
    """Estimated one-rep max (kg) per set, Epley formula: weight x (1 + reps / 30).

    Blank for warm-ups, sets without weight or reps, and sets over 12 reps (too unreliable).
    """
    weight, reps = sets["weight_kg"], sets["reps"]
    est = (weight * (1 + reps / 30)).where(reps != 1, weight)  # one rep is the max itself
    usable = (sets["set_type"] != "warmup") & (weight > 0) & reps.between(1, 12)
    return est.where(usable)


# Main muscle for each Hevy exercise name. Add new exercises here.
MUSCLE_EXERCISES = {
    "Chest": ("Chest Press (Machine)", "Incline Bench Press (Dumbbell)", "Chest Fly (Machine)", "Incline Chest Press (Machine)", "Incline Bench Press (Barbell)", "Push Up", "Chest Dip", "Bench Press (Barbell)", "Bench Press (Dumbbell)", "Butterfly (Pec Deck)", "Low Cable Fly Crossovers", "Bench Press (Cable)",),
    "Back": ("Lat Pulldown - Close Grip (Cable)", "Seated Cable Row - V Grip (Cable)", "Lat Pulldown (Cable)", "Pullover (Dumbbell)", "Pull Up", "Bent Over Row (Barbell)", "Pull Up (Weighted)", "Sternum Pull up (Gironda)", "Seated Cable Row - Bar Wide Grip", "Lat Pulldown (Machine)",),
    "Shoulders": ("Lateral Raise (Dumbbell)", "Lateral Raise (Machine)", "Rear Delt Reverse Fly (Machine)", "Shoulder Press (Dumbbell)", "Seated Overhead Press (Barbell)", "Seated Overhead Press (Dumbbell)", "Overhead Press (Dumbbell)", "Overhead Press (Barbell)", "Single Arm Lateral Raise (Cable)",),
    "Traps": ("Shrug (Barbell)", "Horizontal Kelso Shrugs", "Pulldown Kelso Shrugs",),
    "Biceps": ("Bicep Curl (Barbell)", "Bicep Curl (Cable)", "Hammer Curl (Cable)", "Bicep Curl (Dumbbell)", "Seated Incline Curl (Dumbbell)", "Hammer Curl (Dumbbell)", "Preacher Curl (Barbell)", "Behind the Back Curl (Cable)",),
    "Triceps": ("Triceps Rope Pushdown", "Triceps Pushdown", "Overhead Triceps Extension (Cable)", "Triceps Extension (Dumbbell)", "JM Press (Barbell)", "Single Arm Triceps Pushdown (Cable)", "Single Arm Tricep Extension (Dumbbell)",),
    "Forearms": ("Single Arm Wrist Curl", "Cable Extensors", "Reverse Curl (Dumbbell)", "Behind the Back Wrist Curl (Barbell)", "Behind-the-back Wrist Cable Curl", "Farmers Walk",),
    "Abs": ("Dragonfly", "Leg Raise Parallel Bars", "Crunch (Machine)", "Crunch", "Plank Twists", "Hanging Leg Raise", "Hollow Rock", "Plank",),
    "Lower back": ("Back Extension (Weighted Hyperextension)", "Back Extension (Machine)", "Deadlift (Barbell)",),
    "Quads": ("Leg Extension (Machine)", "Leg Press (Machine)", "Squat (Barbell)", "Lunge (Barbell)", "Lunge (Dumbbell)", "Reverse Lunge (Barbell)",),
    "Hamstrings": ("Romanian Deadlift (Barbell)", "Seated Leg Curl (Machine)",),
    "Glutes": ("Hip Thrust (Machine)", "Reverse Plank",),
    "Calves": ("Seated Calf Raise", "Standing Calf Raise (Barbell)", "Calf Extension (Machine)",),
    "Hip abductors": ("Hip Abduction (Machine)",),
    "Hip adductors": ("Hip Adduction (Machine)",),
}
CONDITIONING_EXERCISES = ("Running", "Rowing Machine", "Burpee", "Burpee Broad Jumps", "Tyre Flip", "Wall Ball", "Thruster (Kettlebell)")


# Muscles that help in an exercise: each gets half a set. Exercises not listed have none.
HELPER_MUSCLES = (
    (("Triceps", "Shoulders",),
     ("Chest Press (Machine)", "Incline Bench Press (Dumbbell)", "Incline Chest Press (Machine)", "Incline Bench Press (Barbell)", "Push Up", "Chest Dip", "Bench Press (Barbell)", "Bench Press (Dumbbell)", "Bench Press (Cable)",)),
    (("Triceps",),
     ("Shoulder Press (Dumbbell)", "Seated Overhead Press (Barbell)", "Seated Overhead Press (Dumbbell)", "Overhead Press (Dumbbell)", "Overhead Press (Barbell)",)),
    (("Chest",),
     ("JM Press (Barbell)",)),
    (("Biceps",),
     ("Lat Pulldown - Close Grip (Cable)", "Seated Cable Row - V Grip (Cable)", "Lat Pulldown (Cable)", "Pull Up", "Bent Over Row (Barbell)", "Pull Up (Weighted)", "Sternum Pull up (Gironda)", "Seated Cable Row - Bar Wide Grip", "Lat Pulldown (Machine)", "Reverse Curl (Dumbbell)",)),
    (("Back",),
     ("Horizontal Kelso Shrugs", "Pulldown Kelso Shrugs", "Rear Delt Reverse Fly (Machine)",)),
    (("Forearms",),
     ("Hammer Curl (Cable)", "Hammer Curl (Dumbbell)",)),
    (("Glutes",),
     ("Squat (Barbell)", "Leg Press (Machine)", "Lunge (Barbell)", "Lunge (Dumbbell)", "Reverse Lunge (Barbell)",)),
    (("Glutes", "Hamstrings",),
     ("Deadlift (Barbell)", "Back Extension (Weighted Hyperextension)", "Back Extension (Machine)",)),
    (("Glutes", "Lower back",),
     ("Romanian Deadlift (Barbell)",)),
    (("Hamstrings",),
     ("Hip Thrust (Machine)",)),
    (("Lower back",),
     ("Reverse Plank",)),
    (("Traps",),
     ("Farmers Walk",)),
)


def weekly_sets_per_muscle(sets: pd.DataFrame) -> pd.DataFrame:
    """Sets per muscle per week (weeks start Monday): main muscle 1 set, helper muscles half.

    Warm-ups and conditioning are left out; unknown exercises show as "Unmapped".
    """
    muscle_of = {name: muscle for muscle, names in MUSCLE_EXERCISES.items() for name in names}
    keep = sets[(sets["set_type"] != "warmup") & ~sets["exercise_title"].isin(CONDITIONING_EXERCISES)]
    day = pd.to_datetime(keep["date"])
    week = (day - pd.to_timedelta(day.dt.weekday, unit="D")).dt.strftime("%Y-%m-%d")
    helpers_of: dict[str, list[str]] = {}
    for muscles, names in HELPER_MUSCLES:
        for name in names:
            helpers_of[name] = list(muscles)
    main = pd.DataFrame({"week_start": week, "muscle": keep["exercise_title"].map(muscle_of).fillna("Unmapped"),
                         "sets": 1.0})
    helper = pd.DataFrame({"week_start": week, "muscle": keep["exercise_title"].map(helpers_of), "sets": 0.5})
    table = pd.concat([main, helper.explode("muscle").dropna(subset=["muscle"])])
    return table.groupby(["week_start", "muscle"], as_index=False)["sets"].sum()


# ===========================================================================
# Weather enrichment (Open-Meteo: free, no API key)
# ===========================================================================
def fetch_run_weather(lat: float, lon: float, start_utc: str, duration_sec: float) -> dict | None:
    try:
        start = pd.Timestamp(start_utc)
        if start.tzinfo is None:
            start = start.tz_localize("UTC")
        end = start + pd.Timedelta(seconds=float(duration_sec or 0))
        age_days = (pd.Timestamp.now(tz="UTC") - start).days
        base = ("https://archive-api.open-meteo.com/v1/archive" if age_days > 30
                else "https://api.open-meteo.com/v1/forecast")
        params = {
            "latitude": round(float(lat), 3),
            "longitude": round(float(lon), 3),
            "hourly": "temperature_2m,relative_humidity_2m,dew_point_2m",
            "start_date": start.strftime("%Y-%m-%d"),
            "end_date": end.strftime("%Y-%m-%d"),
            "timezone": "UTC",
        }
        r = requests.get(base, params=params, timeout=8)
        if r.status_code != 200:
            return None
        h = r.json().get("hourly", {})
        times = pd.to_datetime(h.get("time", []), utc=True)
        if len(times) == 0:
            return None
        frame = pd.DataFrame({
            "t": times,
            "temp": pd.to_numeric(pd.Series(h.get("temperature_2m")), errors="coerce"),
            "rh": pd.to_numeric(pd.Series(h.get("relative_humidity_2m")), errors="coerce"),
            "dew": pd.to_numeric(pd.Series(h.get("dew_point_2m")), errors="coerce"),
        }).dropna()
        if frame.empty:
            return None
        win = frame[(frame["t"] >= start.floor("h")) & (frame["t"] <= end.ceil("h"))]
        if win.empty:
            win = frame.iloc[[int((frame["t"] - start).abs().argmin())]]
        return {
            "temp_c": round(float(win["temp"].mean()), 1),
            "rh_pct": round(float(win["rh"].mean()), 0),
            "dew_c": round(float(win["dew"].mean()), 1),
            "source": "Open-Meteo",
        }
    except Exception:
        return None


def fetch_current_dew_point(lat: float, lon: float) -> float | None:
    try:
        r = requests.get("https://api.open-meteo.com/v1/forecast",
                         params={"latitude": lat, "longitude": lon, "current": "dew_point_2m"}, timeout=6)
        return float(r.json()["current"]["dew_point_2m"])
    except Exception:
        return None


# ===========================================================================
# Signal processing
# ===========================================================================
PROCESS_KEYS = ("cutoff_pace_sec", "fastest_pace_sec", "hr_lag_sec", "bin_sec",
                "filter_dropouts", "min_cadence_spm", "exclude_hills")


def process_run(grp: pd.DataFrame, settings: dict) -> pd.DataFrame:
    """Raw trackpoints for one run -> clean, lag-aligned, steady-state bins."""
    if grp.empty:
        return pd.DataFrame()
    g = grp.sort_values("time").reset_index(drop=True).copy()
    is_indoor = bool(g["lat"].isna().all() or g["lon"].isna().all())
    min_speed = (1000.0 / 600.0) if is_indoor else (1000.0 / settings["cutoff_pace_sec"])
    max_speed = 1000.0 / settings["fastest_pace_sec"]
    lag = int(settings["hr_lag_sec"])
    bin_sec = int(settings["bin_sec"])

    # HR spike filter (optical sensors briefly locking onto cadence, strap dropouts)
    hr = g["hr"].where((g["hr"] > 40) & (g["hr"] < 235))
    hr_med = hr.rolling(15, min_periods=5, center=True).median()
    hr = hr.where((hr - hr_med).abs() <= 20)

    # Cardiac lag: HR at t+lag belongs to the effort at t
    valid_hr = hr.notna()
    if lag > 0 and valid_hr.sum() >= 2:
        g["hr_aligned"] = np.interp(
            g["elapsed_sec"].to_numpy(float) + lag,
            g.loc[valid_hr, "elapsed_sec"].to_numpy(float),
            hr[valid_hr].to_numpy(float),
            left=np.nan, right=np.nan,
        )
    else:
        g["hr_aligned"] = hr

    if settings["filter_dropouts"] and not is_indoor:
        roll = g["speed_ms"].rolling(9, min_periods=3, center=True).median()
        sudden_drop = (roll >= min_speed) & (g["speed_ms"] < 0.72 * roll)
    else:
        sudden_drop = pd.Series(False, index=g.index)

    if settings.get("exclude_hills", True) and not is_indoor and g["altitude_m"].notna().sum() > 30:
        alt = g["altitude_m"].interpolate(limit_area="inside").rolling(15, min_periods=3, center=True).median()
        d_alt = alt.diff(10)
        d_dist = g["distance_m"].diff(10)
        grade = (d_alt / d_dist).where(d_dist >= 20.0)
        hilly = grade.abs() > 0.05
    else:
        hilly = pd.Series(False, index=g.index)

    cad_ok = g["cadence_spm"].isna() | (g["cadence_spm"] >= float(settings["min_cadence_spm"]))
    mask = (
        (g["elapsed_sec"] >= 90.0)
        & g["speed_ms"].between(min_speed, max_speed)
        & g["hr_aligned"].between(70, 230)
        & ~sudden_drop.fillna(False)
        & ~hilly.fillna(False)
        & cad_ok
    )
    v = g.loc[mask].copy()
    if v.empty:
        return pd.DataFrame()

    if bin_sec > 1:
        v["bin_idx"] = (v["elapsed_sec"] // bin_sec).astype(int)
        agg = v.groupby("bin_idx", as_index=False).agg(
            run_id=("run_id", "first"),
            run_date=("run_date", "first"),
            time=("time", "first"),
            elapsed_sec=("elapsed_sec", "mean"),
            speed_ms=("speed_ms", "median"),
            hr=("hr_aligned", "mean"),
            cadence_spm=("cadence_spm", "median"),
            n_pts=("hr_aligned", "size"),
        )
        agg = agg[(agg["speed_ms"] >= min_speed) & (agg["n_pts"] >= max(2, bin_sec // 5))].copy()
    else:
        agg = v.rename(columns={"hr_aligned": "hr"})[
            ["run_id", "run_date", "time", "elapsed_sec", "speed_ms", "hr", "cadence_spm"]
        ].copy()
        agg["n_pts"] = 1

    if agg.empty:
        return pd.DataFrame()
    agg["is_indoor"] = is_indoor
    agg["speed_kmh"] = agg["speed_ms"] * 3.6

    # Keep only bins where effort is steady (no surge onset, no HR collapse)
    dv = agg["speed_kmh"].diff().abs().fillna(0.0)
    dhr = agg["hr"].diff().fillna(0.0)
    steady = (dv <= 0.8) & (dhr >= -4.0)
    if steady.sum() >= 6:
        agg = agg.loc[steady].copy()

    agg["pace_sec"] = 3600.0 / agg["speed_kmh"]
    agg["pace_min"] = agg["pace_sec"] / 60.0
    return agg.reset_index(drop=True)


def process_trackpoints(df: pd.DataFrame, settings: dict) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame()
    parts = [process_run(g, settings) for _, g in df.groupby("run_id", sort=False)]
    parts = [p for p in parts if not p.empty]
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


@st.cache_data(max_entries=4000, show_spinner=False)
def _process_run_cached(path_str: str, mtime_ns: int, settings_key: tuple) -> pd.DataFrame:
    return process_run(_read_run_parquet(path_str, mtime_ns), dict(settings_key))


def build_clean_dataset(store: ProfileStore, meta: list[dict], settings: dict) -> pd.DataFrame:
    key = tuple((k, settings[k]) for k in PROCESS_KEYS)
    parts = []
    for m in meta:
        p = store.run_path(m["run_id"])
        if p.exists():
            part = _process_run_cached(str(p), p.stat().st_mtime_ns, key)
            if not part.empty:
                parts.append(part)
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


# ===========================================================================
# Modelling engine
# ===========================================================================
def _within_run_ls(y, X, codes, w, ridge, target, robust=True):
    """
    Weighted least squares with one free intercept per run ("fixed effects").
    Only pace changes INSIDE a run inform the coefficients, so day-to-day heat/fatigue
    offsets can't masquerade as a slope. A ridge pulls coefficients toward physiological
    priors when a run barely changes pace. Huber reweighting downplays outliers.
    """
    n, p = X.shape
    R = int(codes.max()) + 1
    w_fit = w.copy()
    beta = np.asarray(target, dtype=float).copy()
    for _ in range(3):
        sw = np.maximum(np.bincount(codes, weights=w_fit, minlength=R), 1e-9)
        yb = np.bincount(codes, weights=w_fit * y, minlength=R) / sw
        Xb = np.column_stack([np.bincount(codes, weights=w_fit * X[:, j], minlength=R) / sw for j in range(p)])
        yd = y - yb[codes]
        Xd = X - Xb[codes]
        A = (Xd * w_fit[:, None]).T @ Xd + np.diag(ridge)
        rhs = (Xd * w_fit[:, None]).T @ yd + np.asarray(ridge) * np.asarray(target)
        beta = np.linalg.solve(A, rhs)
        resid = yd - Xd @ beta
        if not robust:
            break
        mad = max(1.4826 * float(np.median(np.abs(resid))), 1.5)
        hub = np.where(np.abs(resid) <= 1.5 * mad, 1.0, 1.5 * mad / np.maximum(np.abs(resid), 1e-9))
        w_fit = w * hub
    a_r = yb - Xb @ beta
    sxx = float(((Xd[:, 0] ** 2) * w_fit).sum())
    return beta, a_r, resid, w_fit, sw, sxx


def fit_hr_speed_model(
    df: pd.DataFrame,
    order: int = 1,
    weight_settled: bool = True,
    half_life_days: float = 21.0,
) -> dict | None:
    if df is None or df.empty or len(df) < 6:
        return None
    df = df.dropna(subset=["speed_kmh", "hr"])
    if len(df) < 6 or df["speed_kmh"].std() < 1e-4:
        return None

    x = df["speed_kmh"].to_numpy(float)
    y = df["hr"].to_numpy(float)
    t_min = df["elapsed_sec"].to_numpy(float) / 60.0 if "elapsed_sec" in df else np.zeros_like(x)
    run_ids = df["run_id"].astype(str).to_numpy() if "run_id" in df else np.array(["r0"] * len(df))
    codes, uniq = pd.factorize(run_ids)
    R = len(uniq)
    n = len(x)

    # Recency: each run's influence halves every `half_life_days`
    if "time" in df:
        tt = pd.to_datetime(df["time"], utc=True).reset_index(drop=True)
        run_t = tt.groupby(codes).min().reset_index(drop=True)
        age_days = ((run_t.max() - run_t).dt.total_seconds() / 86400.0).to_numpy()
    else:
        run_t = pd.Series([pd.NaT] * R)
        age_days = np.zeros(R)
    rec = 0.5 ** (age_days / max(float(half_life_days), 1.0))

    settle = (0.15 + 0.85 * (1.0 - np.exp(-np.maximum(0.0, t_min - 1.5) / 5.0))
              if weight_settled and t_min.max() > 3.0 else np.ones(n))
    w = settle * (0.3 + 0.7 * rec[codes])
    w = w / w.mean()

    # ----- base model: within-run linear slope + per-run intercepts -----
    beta, a_r, resid, w_fit, sw, sxx = _within_run_ls(
        y, x[:, None], codes, w, ridge=[PRIOR_STRENGTH], target=[PRIOR_SLOPE])
    slope = float(beta[0])
    constrained = False
    if not (4.0 <= slope <= 20.0):
        slope, constrained = PRIOR_SLOPE, True
        sw_ = np.maximum(np.bincount(codes, weights=w, minlength=R), 1e-9)
        a_r = np.bincount(codes, weights=w * (y - slope * x), minlength=R) / sw_
        resid = y - slope * x - a_r[codes]
        w_fit = w
    prior_share = PRIOR_STRENGTH / (sxx + PRIOR_STRENGTH)

    n_r = np.bincount(codes, minlength=R).astype(float)
    W_r = rec * np.minimum(n_r, 60.0)
    a_pool = float(np.sum(W_r * a_r) / np.sum(W_r))
    if R >= 3:
        tau = float(np.sqrt(np.sum(W_r * (a_r - a_pool) ** 2) / np.sum(W_r)))
        tau = max(tau, 1.5)
    else:
        tau = 3.0
    dof = max(n - R - 1, 1)
    s_within = max(float(np.sqrt(np.sum(w_fit * resid ** 2) / np.sum(w_fit) * n / dof)), 1.0)
    s_err = float(np.sqrt(s_within ** 2 + tau ** 2))

    y_hat = slope * x + a_r[codes]
    ss_res = float(np.sum(w * (y - y_hat) ** 2))
    ss_tot = float(np.sum(w * (y - np.average(y, weights=w)) ** 2))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0

    run_intercepts = {
        str(uniq[i]): {
            "a": float(a_r[i]),
            "n": int(n_r[i]),
            "time": (run_t.iloc[i].isoformat() if pd.notna(run_t.iloc[i]) else None),
            "v_mean": float(np.mean(x[codes == i])),
            "hr_mean": float(np.mean(y[codes == i])),
        }
        for i in range(R)
    }

    model = {
        "order": 1,
        "coeffs": np.array([slope, a_pool]),
        "constrained": constrained or prior_share > 0.6,
        "prior_share": float(prior_share),
        "iso_v": None,
        "iso_hr": None,
        "drift_bpm_per_min": 0.0,
        "t_ref_min": 0.0,
        "n": n,
        "n_runs": R,
        "dof": dof,
        "r2": r2,
        "s_err": s_err,
        "s_within": s_within,
        "tau": tau,
        "t_crit": 1.0,
        "x_mean": float(np.average(x, weights=w)),
        "sxx": float(sxx + PRIOR_STRENGTH),
        "v_min": float(np.min(x)),
        "v_max": float(np.max(x)),
        "run_intercepts": run_intercepts,
        "is_calibration": False,
    }

    # ----- optional families built on top of the base model -----
    if order == 4 and np.std(t_min) > 1.0:
        X = np.column_stack([x, t_min])
        b, a_r4, res4, wf4, _, _ = _within_run_ls(y, X, codes, w, ridge=[PRIOR_STRENGTH, 1e-6], target=[PRIOR_SLOPE, 0.0])
        b1, b2 = float(b[0]), float(np.clip(b[1], -0.5, 1.5))
        if 4.0 <= b1 <= 20.0:
            t_ref = float(np.average(t_min, weights=w))
            a4 = float(np.sum(W_r * a_r4) / np.sum(W_r))
            model.update(order=4, coeffs=np.array([b1, a4 + b2 * t_ref]), drift_bpm_per_min=b2, t_ref_min=t_ref)

    elif order == 2 and sxx > 150 and len(np.unique(np.round(x, 1))) >= 6:
        x0 = 11.0
        xc = x - x0
        X = np.column_stack([xc, xc ** 2])
        b, a_r2, _, _, _, _ = _within_run_ls(y, X, codes, w, ridge=[PRIOR_STRENGTH, 5.0], target=[PRIOR_SLOPE, 0.0])
        b1, b2 = float(b[0]), float(b[1])
        a2 = float(np.sum(W_r * a_r2) / np.sum(W_r))
        coeffs = np.array([b2, b1 - 2 * b2 * x0, a2 - b1 * x0 + b2 * x0 ** 2])
        v_chk = np.linspace(x.min(), x.max(), 12)
        if np.all(2 * coeffs[0] * v_chk + coeffs[1] >= 3.0):
            model.update(order=2, coeffs=coeffs)

    elif order == 3 and n >= 60:
        # Isotonic on day-adjusted HR (each run shifted onto the pooled baseline)
        y_adj = y - (a_r[codes] - a_pool)
        idx = np.argsort(x)
        iso = isotonic_regression(y_adj[idx], weights=w[idx], increasing=True)
        iso_df = (pd.DataFrame({"v": np.round(x[idx], 2), "hr": np.asarray(iso.x, float)})
                  .groupby("v", as_index=False)["hr"].mean())
        if len(iso_df) >= 4:
            model.update(order=3, iso_v=iso_df["v"].to_numpy(float), iso_hr=iso_df["hr"].to_numpy(float))

    return model


def fit_calibration_model(cal_points: list[dict], target_env: str = "Outdoor",
                          manual_heat_offset_bpm: float = 10.0) -> dict | None:
    if not cal_points:
        return None
    df = pd.DataFrame(cal_points)
    if not {"speed_kmh", "hr", "env"}.issubset(df.columns):
        return None
    df["speed_kmh"] = pd.to_numeric(df["speed_kmh"], errors="coerce")
    df["hr"] = pd.to_numeric(df["hr"], errors="coerce")
    df = df.dropna(subset=["speed_kmh", "hr", "env"])
    df = df[df["speed_kmh"].between(4.0, 26.0) & df["hr"].between(70, 230)]
    if len(df) < 2:
        return None

    x = df["speed_kmh"].to_numpy(float)
    y = df["hr"].to_numpy(float)
    is_out = df["env"].astype(str).str.lower().str.contains("out").to_numpy(float)
    n = len(df)
    has_in, has_out = bool((is_out == 0).any()), bool((is_out == 1).any())
    constrained, heat_empirical = False, False

    def anchored(env_mask):
        return float(np.mean(y[env_mask] - PRIOR_SLOPE * x[env_mask]))

    if has_in and has_out:
        A = np.column_stack([x, is_out, np.ones(n)])
        heat_empirical = True
        if n >= 4 and np.linalg.matrix_rank(A) == 3:
            beta, *_ = np.linalg.lstsq(A, y, rcond=None)
            b1, heat, b0_in = map(float, beta)
            if not (4.0 <= b1 <= 20.0):
                constrained, b1 = True, PRIOR_SLOPE
                b0_in, heat = anchored(is_out == 0), anchored(is_out == 1) - anchored(is_out == 0)
            dof = max(n - 3, 1)
        else:
            constrained, b1 = True, PRIOR_SLOPE
            b0_in = anchored(is_out == 0)
            heat = anchored(is_out == 1) - b0_in
            dof = max(n - 2, 1)
        y_hat = b1 * x + heat * is_out + b0_in
    else:
        heat = float(manual_heat_offset_bpm)
        if np.std(x) > 0.3 and n >= 3:
            res = stats.linregress(x, y)
            b1, b0_obs = float(res.slope), float(res.intercept)
            if not (4.0 <= b1 <= 20.0):
                constrained, b1 = True, PRIOR_SLOPE
                b0_obs = float(np.mean(y) - b1 * np.mean(x))
        else:
            constrained, b1 = True, PRIOR_SLOPE
            b0_obs = float(np.mean(y) - b1 * np.mean(x))
        b0_in = b0_obs if has_in else b0_obs - heat
        y_hat = b1 * x + b0_obs
        dof = max(n - 2, 1)

    b0_out = b0_in + heat
    resid = y - y_hat
    ss_res = float(np.sum(resid ** 2))
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    s_err = max(math.sqrt(ss_res / dof), 4.0) if n > 2 else 5.0  # one test day understates day-to-day swing
    return {
        "order": 1,
        "coeffs": np.array([b1, b0_out if target_env == "Outdoor" else b0_in]),
        "b0_indoor": b0_in,
        "b0_outdoor": b0_out,
        "heat_offset_bpm": heat,
        "heat_empirical": heat_empirical,
        "target_env": target_env,
        "constrained": constrained,
        "prior_share": 1.0 if constrained else 0.0,
        "iso_v": None,
        "iso_hr": None,
        "drift_bpm_per_min": 0.0,
        "t_ref_min": 0.0,
        "n": n,
        "n_runs": n,
        "dof": dof,
        "r2": 1.0 - ss_res / ss_tot if ss_tot > 0 else 1.0,
        "s_err": s_err,
        "t_crit": 1.0,
        "x_mean": float(x.mean()),
        "sxx": float(max(np.sum((x - x.mean()) ** 2), 1.0)),
        "v_min": float(x.min()),
        "v_max": float(x.max()),
        "run_intercepts": {},
        "is_calibration": True,
    }


def fit_heat_model(model: dict | None, meta_by_id: dict[str, dict], half_life_days: float) -> dict | None:
    """Regress each outdoor run's baseline (intercept) on dew point to get the runner's personal heat cost."""
    if not model or not model.get("run_intercepts"):
        return None
    rows = []
    for rid, info in model["run_intercepts"].items():
        wx = (meta_by_id.get(rid) or {}).get("weather") or {}
        if wx.get("dew_c") is None or info.get("time") is None:
            continue
        rows.append((float(wx["dew_c"]), info["a"], min(info["n"], 60), pd.Timestamp(info["time"])))
    if len(rows) < 6:
        return None
    d = pd.DataFrame(rows, columns=["dew", "a", "n", "t"])
    if d["dew"].std() < 0.8:
        return None
    w = d["n"].to_numpy(float)
    X = np.column_stack([d["dew"], np.ones(len(d))])
    beta, *_ = np.linalg.lstsq(X * np.sqrt(w)[:, None], d["a"].to_numpy() * np.sqrt(w), rcond=None)
    slope = float(beta[0])
    age = (d["t"].max() - d["t"]).dt.total_seconds().to_numpy() / 86400.0
    rec_w = w * 0.5 ** (age / max(half_life_days, 1.0))
    r = float(np.corrcoef(d["dew"], d["a"])[0, 1]) if len(d) > 2 else 0.0
    # How sure are we? Standard error of the slope (weighted least squares), 90% range and p-value.
    dof = len(d) - 2
    res = d["a"].to_numpy() - X @ beta
    s2 = float(np.sum(w * res ** 2) / dof / np.mean(w))
    cov = s2 * np.linalg.inv((X * (w / np.mean(w))[:, None]).T @ X)
    se = float(np.sqrt(max(cov[0, 0], 0.0)))
    t_stat = slope / se if se > 0 else 0.0
    p_value = float(2 * stats.t.sf(abs(t_stat), dof)) if se > 0 else 1.0
    t90 = float(stats.t.ppf(0.95, dof))
    return {
        "se": se, "p": p_value, "lo90": slope - t90 * se, "hi90": slope + t90 * se,
        "slope_bpm_per_c": float(np.clip(slope, 0.0, 3.0)),
        "raw_slope": slope,
        "dew_ref": float(np.sum(rec_w * d["dew"]) / np.sum(rec_w)),
        "n": len(d),
        "r": r,
        "points": d,
        "intercept": float(beta[1]),
    }


def trend_change(earlier, recent, min_recent: int = 3, min_earlier: int = 3) -> dict:
    """Did easy pace (min/km) change between earlier runs and recent runs?

    Uses the same 95% range as compare_blocks, so a few noisy runs cannot give a confident
    verdict. Returns seconds per km (positive = faster now) and a verdict:
    "faster", "slower", "no clear change" or "not enough data".
    """
    e = np.asarray(earlier, dtype=float)
    r = np.asarray(recent, dtype=float)
    e, r = e[np.isfinite(e)], r[np.isfinite(r)]
    out = {"verdict": "not enough data", "n_earlier": len(e), "n_recent": len(r)}
    if len(e) < min_earlier or len(r) < min_recent:
        return out
    va, vb = e.var(ddof=1) / len(e), r.var(ddof=1) / len(r)
    diff = (e.mean() - r.mean()) * 60  # seconds per km, positive = faster now
    half = 0.0
    if va + vb > 0:
        freedom = (va + vb) ** 2 / ((va ** 2 / (len(e) - 1) if va else 0.0) + (vb ** 2 / (len(r) - 1) if vb else 0.0))
        half = float(stats.t.ppf(0.975, freedom)) * math.sqrt(va + vb) * 60
    low, high = diff - half, diff + half
    verdict = "faster" if low > 0 else "slower" if high < 0 else "no clear change"
    out.update(diff_sec=float(diff), low_sec=float(low), high_sec=float(high), verdict=verdict)
    return out


def predict_hr_from_speed(model: dict, v_kmh):
    v = np.asarray(v_kmh, dtype=float)
    if model["order"] == 3 and model.get("iso_v") is not None:
        hr = np.interp(v, model["iso_v"], model["iso_hr"])
    else:
        hr = np.polyval(model["coeffs"], v)
    lev = 1.0 / max(model["n"], 1) + (v - model["x_mean"]) ** 2 / max(model["sxx"], 1e-6)
    half = model["t_crit"] * model["s_err"] * np.sqrt(1.0 + lev)
    return hr, hr - half, hr + half


def predict_speed_from_hr(model: dict, target_hr: float) -> tuple[float | None, float | None, float | None]:
    s = model["s_err"]
    if model["order"] == 3 and model.get("iso_v") is not None:
        hr_arr, v_arr = model["iso_hr"], model["iso_v"]
        if target_hr < hr_arr[0] or target_hr > hr_arr[-1]:
            return None, None, None
        mid = float(np.interp(target_hr, hr_arr, v_arr))
        lo = float(np.interp(max(hr_arr[0], target_hr - s), hr_arr, v_arr))
        hi = float(np.interp(min(hr_arr[-1], target_hr + s), hr_arr, v_arr))
        return mid, min(lo, hi), max(lo, hi)
    c = model["coeffs"]
    if model["order"] in (1, 4):
        slope, icpt = float(c[0]), float(c[1])
        if abs(slope) < 1e-5:
            return None, None, None
        mid = (target_hr - icpt) / slope
        lev = 1.0 / max(model["n"], 1) + (mid - model["x_mean"]) ** 2 / max(model["sxx"], 1e-6)
        half = model["t_crit"] * s * math.sqrt(1.0 + lev) / abs(slope)  # wider away from the data
        return float(mid), float(mid - half), float(mid + half)
    a, b, cc = c[0], c[1], c[2] - target_hr
    roots = np.roots([a, b, cc])
    real = [float(r.real) for r in roots if abs(r.imag) < 1e-6 and 4.0 <= r.real <= 26.0]
    if not real:
        return None, None, None
    mid = min(real, key=lambda r: abs(r - model["x_mean"]))
    local = max(abs(2 * a * mid + b), 1.0)
    return mid, max(4.0, mid - s / local), min(26.0, mid + s / local)


def shift_model(model: dict, bpm: float) -> dict:
    """Copy of a model with its HR baseline moved by `bpm` (used for heat adjustment)."""
    m = dict(model)
    c = np.array(model["coeffs"], dtype=float).copy()
    c[-1] += bpm
    m["coeffs"] = c
    if model.get("iso_hr") is not None:
        m["iso_hr"] = np.asarray(model["iso_hr"]) + bpm
    return m


def assess_model_confidence(model: dict) -> tuple[str, str, str, str]:
    s = model["s_err"]
    span = model["v_max"] - model["v_min"]
    if model.get("is_calibration"):
        if model["n"] >= 4 and model.get("heat_empirical") and not model.get("constrained") and s <= 5.0:
            return ("conf-high", "●", "High confidence (calibrated)",
                    "Built from settled step-test stages in both air-con and outdoor heat.")
        if model["n"] >= 3 and not model.get("constrained"):
            tip = ("Add 2–3 outdoor track stages in Calibrate to measure your real heat cost."
                   if not model.get("heat_empirical") else "Solid fit across the speeds you tested.")
            return ("conf-med", "●", "Good calibration", tip)
        return ("conf-med", "●", "Starter calibration",
                "Add 3–4 stages from easy to hard in Calibrate (with at least two speeds per environment) to sharpen every zone.")

    if model.get("constrained"):
        return ("conf-low", "●", "Physics-assisted estimate",
                f"Your runs barely change pace, so the slope leans on a typical {PRIOR_SLOPE:.0f} bpm per km/h. "
                "One run with clear pace steps (a progression run or a step test) will personalise it.")
    if s <= 6.0 and model["n"] >= 60 and model.get("n_runs", 1) >= 3:
        return ("conf-high", "●", "High confidence",
                f"Consistent response across {model.get('n_runs', 1)} runs (typical day-to-day swing ±{s:.0f} bpm).")
    if s <= 9.5 and model["n"] >= 25:
        return ("conf-med", "●", "Moderate confidence",
                f"Day-to-day swing is ±{s:.0f} bpm (heat, sleep, fatigue). More runs, or a step test, will narrow the windows.")
    return ("conf-low", "●", "Rough estimate",
            f"Few runs or a lot of scatter (±{s:.0f} bpm over a {span:.1f} km/h range). Keep logging steady runs.")


def build_hr_zones(hr_max: int, hr_rest: int) -> list[dict]:
    hrr = max(hr_max - hr_rest, 40)
    specs = [
        ("Z1", "Recovery", "Very easy shuffle, active recovery", 0.50, 0.60, "#7C8A99"),
        ("Z2", "Aerobic Base", "Conversational, builds the engine", 0.60, 0.70, "#5BB5E8"),
        ("Z3", "Tempo", "Steady and rhythmic, short sentences", 0.70, 0.80, "#6FD39A"),
        ("Z4", "Threshold", "Comfortably hard, 20–40 min race effort", 0.80, 0.90, "#F2B84B"),
        ("Z5", "VO₂ Max", "All-out, 2.4 km and hard intervals", 0.90, 1.00, "#F0624D"),
    ]
    zones = []
    for code, name, feel, lo, hi, color in specs:
        lo_bpm = int(round(hr_rest + lo * hrr))
        hi_bpm = hr_max if code == "Z5" else int(round(hr_rest + hi * hrr)) - 1
        zones.append({"code": code, "name": name, "feel": feel, "lo_bpm": lo_bpm, "hi_bpm": hi_bpm,
                      "mid_bpm": int(round(0.5 * (lo_bpm + hi_bpm))), "color": color})
    return zones


def zone_for_hr(zones: list[dict], hr: float) -> dict | None:
    if hr < zones[0]["lo_bpm"]:
        return None
    return next((z for z in zones if z["lo_bpm"] <= round(hr) <= z["hi_bpm"]), zones[-1])


# ===========================================================================
# Per-run analytics shared by Run Detail and the AI Coach
# ===========================================================================
def lag_align(g: pd.DataFrame, lag_sec: int) -> np.ndarray:
    valid = g["hr"].notna()
    if lag_sec > 0 and valid.sum() >= 2:
        return np.interp(g["elapsed_sec"].to_numpy(float) + lag_sec,
                         g.loc[valid, "elapsed_sec"].to_numpy(float),
                         g.loc[valid, "hr"].to_numpy(float), left=np.nan, right=np.nan)
    return g["hr"].to_numpy(float)


def compute_splits(g: pd.DataFrame, expected_fn, treadmill_kmh: float = 0.0) -> pd.DataFrame:
    if g["distance_m"].isna().all() or float(g["distance_m"].max() or 0) < 500:
        return pd.DataFrame()
    g = g.copy()
    g["km_idx"] = (g["distance_m"].ffill().fillna(0.0) // 1000.0).astype(int) + 1
    rows = []
    for km, k in g.groupby("km_idx"):
        k_dist = float(k["distance_m"].iloc[-1] - k["distance_m"].iloc[0])
        k_dur = float(k["elapsed_sec"].iloc[-1] - k["elapsed_sec"].iloc[0])
        if k_dist < 150.0 or k_dur <= 5.0:
            continue
        v = treadmill_kmh if treadmill_kmh > 0 else (k_dist / 1000.0) / (k_dur / 3600.0)
        hr = float(k["hr"].mean()) if k["hr"].notna().any() else np.nan
        exp = float(expected_fn(v))
        alt = k["altitude_m"].dropna()
        rows.append({
            "km": f"{km}" if k_dist >= 850 else f"{km} ({k_dist / 1000:.2f})",
            "pace": kmh_to_pace_str(v),
            "speed_kmh": round(v, 2),
            "hr": round(hr, 1) if np.isfinite(hr) else np.nan,
            "exp_hr": round(exp, 1),
            "delta": round(hr - exp, 1) if np.isfinite(hr) else np.nan,
            "cadence": round(float(k["cadence_spm"].mean())) if k["cadence_spm"].notna().any() else np.nan,
            "elev_d": round(float(alt.iloc[-1] - alt.iloc[0]), 1) if len(alt) >= 2 else np.nan,
        })
    return pd.DataFrame(rows)


def resolve_benchmark(cal_points, clean_all, settings, run_env) -> dict:
    """Best available equation for 'expected HR' in this environment: calibration first, then runs."""
    heat_fb = float(settings.get("manual_heat_offset_bpm", 10.0))
    cal = fit_calibration_model(cal_points, target_env=run_env, manual_heat_offset_bpm=heat_fb)
    if cal is not None:
        return {
            "slope": float(cal["coeffs"][0]), "b0_in": cal["b0_indoor"], "b0_out": cal["b0_outdoor"],
            "heat": cal["heat_offset_bpm"],
            "heat_src": "Measured" if cal["heat_empirical"] else "Manual fallback estimate",
            "label": f"Calibration curve ({cal['n']} stages, R²={cal['r2']:.2f}, σ=±{cal['s_err']:.1f} bpm)",
            "has_cal": True,
        }
    env_df = clean_all[clean_all["is_indoor"] == (run_env == "Indoor")] if not clean_all.empty else pd.DataFrame()
    fb = fit_hr_speed_model(env_df, order=1, half_life_days=settings["half_life_days"]) if len(env_df) >= 6 else None
    if fb is not None:
        slope, b0 = float(fb["coeffs"][0]), float(fb["coeffs"][1])
        b0_in = b0 if run_env == "Indoor" else b0 - heat_fb
        return {
            "slope": slope, "b0_in": b0_in, "b0_out": b0_in + heat_fb, "heat": heat_fb,
            "heat_src": "Manual fallback estimate",
            "label": f"Recent-runs model ({fb['n_runs']} runs, {fb['n']} clean bins, σ=±{fb['s_err']:.1f} bpm)",
            "has_cal": False,
        }
    return {"slope": PRIOR_SLOPE, "b0_in": 45.0, "b0_out": 45.0 + heat_fb, "heat": heat_fb,
            "heat_src": "Default prior", "label": "Default aerobic prior (no data yet)", "has_cal": False}


def telemetry_block_index(elapsed_sec: pd.Series, block_sec: int) -> pd.Series:
    """Which block each reading falls in. Blocks can be as short as 5 s."""
    return (elapsed_sec // max(int(block_sec), 5)).astype(int)


def build_ai_analysis_bundle(
    profile_name: str, run_slice: pd.DataFrame, run_meta: dict, runs_meta: list[dict], settings: dict,
    zones: list[dict], cal_points: list[dict], clean_all: pd.DataFrame, env_choice: str,
    workout_intent: str, rpe_score: int, user_notes: str, block_sec: int = 60,
    treadmill_override_kmh: float = 0.0, context_lines: list[str] | None = None,
) -> tuple[str, dict, pd.DataFrame]:
    g = run_slice.sort_values("elapsed_sec").reset_index(drop=True).copy()
    g["speed_kmh"] = g["speed_ms"] * 3.6
    if treadmill_override_kmh > 0:
        g["speed_kmh"] = float(treadmill_override_kmh)
        g["distance_m"] = (treadmill_override_kmh / 3.6) * g["elapsed_sec"]

    auto_indoor = bool(g["lat"].isna().all() or g["lon"].isna().all())
    run_env = ("Indoor" if auto_indoor else "Outdoor") if env_choice == "Auto" else env_choice
    bm = resolve_benchmark(cal_points, clean_all, settings, run_env)
    slope, b0 = bm["slope"], (bm["b0_in"] if run_env == "Indoor" else bm["b0_out"])
    expected = lambda v: slope * v + b0  # noqa: E731

    lag = int(settings.get("hr_lag_sec", 25))
    g["hr_lagged"] = lag_align(g, lag)
    g["exp_hr"] = np.where(g["speed_kmh"] > 2.0, expected(g["speed_kmh"]), np.nan)
    g["delta"] = g["hr_lagged"] - g["exp_hr"]

    dur = float(g["elapsed_sec"].iloc[-1]) if not g.empty else 0.0
    dist = float(g["distance_m"].dropna().iloc[-1]) if g["distance_m"].notna().any() else 0.0
    avg_v = (dist / 1000) / (dur / 3600) if dur > 0 and dist > 0 else float(g["speed_kmh"].mean())
    hr_s = g["hr"].dropna()
    avg_hr = float(hr_s.mean()) if not hr_s.empty else np.nan
    max_hr = float(hr_s.max()) if not hr_s.empty else np.nan
    avg_cad = float(g["cadence_spm"].mean()) if g["cadence_spm"].notna().any() else np.nan
    avg_w = float(g["watts"].mean()) if g["watts"].notna().any() else np.nan
    elev = elevation_gain_m(g["altitude_m"]) if g["altitude_m"].notna().any() else 0.0

    settled = g[(g["elapsed_sec"] >= 90) & (g["speed_kmh"] >= 6.0) & g["hr_lagged"].notna()]
    if len(settled) >= 10:
        sv, shr, sexp = settled["speed_kmh"].mean(), settled["hr_lagged"].mean(), settled["exp_hr"].mean()
        sdelta = shr - sexp
        ef = (sv * 1000 / 60) / shr
        mid = len(settled) // 2
        ef1 = (settled["speed_kmh"].iloc[:mid].mean() * 1000 / 60) / settled["hr_lagged"].iloc[:mid].mean()
        ef2 = (settled["speed_kmh"].iloc[mid:].mean() * 1000 / 60) / settled["hr_lagged"].iloc[mid:].mean()
        drift = (ef1 - ef2) / ef1 * 100 if ef1 > 0 else np.nan
        h1, h2 = settled["delta"].iloc[:mid].mean(), settled["delta"].iloc[mid:].mean()
    else:
        sv, shr, sexp, sdelta, ef, drift, h1, h2 = avg_v, avg_hr, np.nan, np.nan, np.nan, np.nan, np.nan, np.nan

    zone_pcts: dict[str, float] = {}
    if not hr_s.empty:
        tot = len(hr_s)
        below = int((hr_s < zones[0]["lo_bpm"]).sum())
        if below:
            zone_pcts["<Z1"] = round(100 * below / tot, 1)
        for z in zones:
            zone_pcts[z["code"]] = round(100 * int(hr_s.between(z["lo_bpm"], z["hi_bpm"]).sum()) / tot, 1)
    primary_zone = max(((k, v) for k, v in zone_pcts.items() if k.startswith("Z")), key=lambda kv: kv[1], default=("—", 0))[0]

    splits = compute_splits(g, expected, treadmill_override_kmh)

    g["blk"] = telemetry_block_index(g["elapsed_sec"], block_sec)
    has_cad, has_alt, has_pwr = g["cadence_spm"].notna().any(), g["altitude_m"].notna().any(), g["watts"].notna().any()
    header = ["time_min", "dist_km", "pace_minkm", "speed_kmh", "hr_bpm", "exp_hr", "hr_delta"]
    header += (["cadence_spm"] if has_cad else []) + (["alt_m"] if has_alt else []) + (["watts"] if has_pwr else [])
    csv_rows, chart_rows = [",".join(header)], []
    for _, b in g.groupby("blk"):
        t = float(b["elapsed_sec"].iloc[-1]) / 60
        d_km = float(b["distance_m"].dropna().iloc[-1]) / 1000 if b["distance_m"].notna().any() else 0.0
        v = float(b["speed_kmh"].median()) if b["speed_kmh"].notna().any() else 0.0
        hr_m = float(b["hr"].mean()) if b["hr"].notna().any() else np.nan
        exp_m = expected(v) if v > 2 else np.nan
        dl = hr_m - exp_m if np.isfinite(hr_m) and np.isfinite(exp_m) else np.nan
        p = kmh_to_pace_str(v) if v > 2 else "0:00"
        chart_rows.append({"time_min": t, "actual_hr": hr_m, "expected_hr": exp_m, "speed_kmh": v, "pace_str": p})
        row = [f"{t:.2f}" if block_sec < 60 else f"{t:.1f}", f"{d_km:.2f}", p, f"{v:.2f}", fmt_num(hr_m, ".1f", ""), fmt_num(exp_m, ".1f", ""), fmt_num(dl, "+.1f", "")]
        if has_cad:
            row.append(fmt_num(b["cadence_spm"].median(), ".0f", ""))
        if has_alt:
            row.append(fmt_num(b["altitude_m"].mean(), ".1f", ""))
        if has_pwr:
            row.append(fmt_num(b["watts"].mean(), ".0f", ""))
        csv_rows.append(",".join(row))

    recent = []
    for m in reversed(runs_meta):
        if m["run_id"] == run_meta["run_id"]:
            continue
        km = m["distance_m"] / 1000
        wx = m.get("weather") or {}
        wx_s = f" | {wx['temp_c']}°C, dew {wx['dew_c']}°C" if wx.get("dew_c") is not None else ""
        recent.append(f"  - {m['run_date']} | {km:.2f} km in {sec_to_hms_str(m['duration_sec'])} "
                      f"(avg {sec_to_pace_str(m['duration_sec'] / km) if km > 0.2 else '--:--'}/km) | "
                      f"Avg/Max HR {m.get('avg_hr') or '—'}/{m.get('max_hr') or '—'}{wx_s}")
        if len(recent) >= 6:
            break

    wx = run_meta.get("weather") or {}
    wx_line = (f"{wx['temp_c']}°C, RH {wx['rh_pct']:.0f}%, dew point {wx['dew_c']}°C ({dew_point_label(wx['dew_c'])})"
               if wx.get("dew_c") is not None else "Not available")
    k_pace = 60.0 * slope
    zone_lines = [f"  - {z['code']} ({z['name']}): {z['lo_bpm']}–{z['hi_bpm']} bpm" for z in zones]
    anchor_lines = [
        f"  - {pt.get('date', '—')} | {pt.get('env', '—')} | {float(pt.get('speed_kmh', 0)):.2f} km/h "
        f"({pt.get('pace', '--:--')}/km) → {float(pt.get('hr', 0)):.1f} bpm" + (f" [{pt['note']}]" if pt.get("note") else "")
        for pt in cal_points
    ]

    P = [
        "# Running Workout Audit & Training Optimisation Request",
        "",
        "Act as an expert exercise physiologist and data-driven running coach. Analyse my workout against my "
        "HR–pace equations, which separate air-con treadmill baselines from Singapore outdoor heat. "
        "Be direct, quantitative and specific. If the data is ambiguous, say so rather than guessing.",
        "",
        "## 1. Athlete physiology & HR zones",
        f"- **Athlete:** {profile_name}",
        f"- **HR max:** {settings['hr_max']} bpm | **Resting HR:** {settings['hr_rest']} bpm | **HRR:** {settings['hr_max'] - settings['hr_rest']} bpm",
        "- **Karvonen zones:**", *zone_lines,
        "",
        "## 2. HR vs speed/pace equations",
        f"- **Source:** {bm['label']}",
        f"- **Outdoor heat offset:** {bm['heat']:+.1f} bpm ({bm['heat_src']})",
        f"- **Indoor (air-con):** `HR(v) = {slope:.2f}·v + {bm['b0_in']:.1f}` (v in km/h) ⇔ `HR(p) = {bm['b0_in']:.1f} + {k_pace:.0f}/p` (p in min/km)",
        f"- **Outdoor (SG heat):** `HR(v) = {slope:.2f}·v + {bm['b0_out']:.1f}` ⇔ `HR(p) = {bm['b0_out']:.1f} + {k_pace:.0f}/p`",
        f"- **Benchmark used for this run:** {run_env}",
    ]
    if anchor_lines:
        P += ["- **Calibration anchor points:**", *anchor_lines]
    P += [
        "",
        "## 3. This workout",
        f"- **File:** {run_meta['file_name']} | **Date:** {run_meta['run_date']} | **Environment:** {run_env}",
        f"- **Weather:** {wx_line}",
        f"- **Intended workout:** {workout_intent} | **RPE:** {rpe_score}/10",
        f"- **Treadmill speed override:** {f'{treadmill_override_kmh:.2f} km/h' if treadmill_override_kmh > 0 else 'No'}",
        f"- **Athlete notes:** {user_notes.strip() or 'None'}",
        f"- **Distance:** {dist / 1000:.2f} km | **Duration:** {sec_to_hms_str(dur)} | **Avg pace:** {kmh_to_pace_str(avg_v)}/km ({avg_v:.2f} km/h)",
        f"- **Avg HR:** {fmt_num(avg_hr)} bpm | **Max HR:** {fmt_num(max_hr, '.0f')} bpm"
        + (f" | **Cadence:** {avg_cad:.0f} spm" if np.isfinite(avg_cad) else "")
        + (f" | **Power:** {avg_w:.0f} W" if np.isfinite(avg_w) else "")
        + (f" | **Elev gain:** +{elev:.0f} m" if elev >= 3 else ""),
        f"- **Time in zones:** {' | '.join(f'{k}: {v:.0f}%' for k, v in zone_pcts.items()) or 'N/A'}",
        f"- **Settled comparison (after 90 s, HR shifted {lag} s for lag):**",
        f"  - Settled speed {fmt_num(sv, '.2f')} km/h ({kmh_to_pace_str(sv)}/km) → expected {fmt_num(sexp)} bpm, actual {fmt_num(shr)} bpm "
        f"(**Δ {fmt_num(sdelta, '+.1f')} bpm**; negative = fitter/cooler than baseline)",
        f"  - First half vs second half Δ: {fmt_num(h1, '+.1f')} → {fmt_num(h2, '+.1f')} bpm",
        f"  - Efficiency factor {fmt_num(ef, '.2f')} m/beat | Aerobic decoupling {fmt_num(drift, '+.1f')}%",
    ]
    if recent:
        P += ["- **Recent training (other runs):**", *recent]
    if not splits.empty:
        P += ["", "## 4. Per-km splits", "| km | Pace | km/h | HR | Exp HR | Δ | Cadence | Elev Δ |",
              "|:--|:-:|:-:|:-:|:-:|:-:|:-:|:-:|"]
        for _, s in splits.iterrows():
            P.append(f"| {s['km']} | {s['pace']} | {s['speed_kmh']:.2f} | {fmt_num(s['hr'])} | {s['exp_hr']:.1f} | "
                     f"{fmt_num(s['delta'], '+.1f')} | {fmt_num(s['cadence'], '.0f')} | {fmt_num(s['elev_d'], '+.1f')} |")
    P += [
        "", f"## 5. Telemetry ({block_sec}-second blocks, CSV)", "```csv", *csv_rows, "```",
        *(context_lines or []),
        "",
        "## 7. What I want from you",
        "1. **Versus my curve:** read the HR delta and how it changes across the splits. Separate the warm-up ramp, heat/cardiac drift, surges and any real fitness change.",
        "2. **Execution:** did I hit the intended stimulus or drift into the wrong zone? Cite timestamps or km.",
        "3. **Calibration check:** given the residuals and the weather, should my indoor/outdoor equations or heat offset be updated? By how much?",
        "4. **Next session:** 2–3 specific numerical prescriptions (pace or HR cap, duration, hydration/heat strategy), "
        "taking my pain, sleep, soreness and lifting into account.",
        "5. **Rehab and recovery:** how do pain, sleep, soreness, lifting and running load line up? Say where there is "
        "too little data to tell. Do not diagnose me or change my physio's exercises; list what I should raise with "
        "my physio.",
        "6. **Experiments:** does this data say anything about them, and is anything else changing at the same time "
        "that would muddy the answer?",
    ]
    summary = {"run_env": run_env, "settled_delta": sdelta, "drift_pct": drift, "ef": ef,
               "primary_zone": primary_zone, "has_cal": bm["has_cal"]}
    return "\n".join(P), summary, pd.DataFrame(chart_rows)


# ===========================================================================
# ======================  UI LAYER (Streamlit)  ==============================
# ===========================================================================
CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@500;600;700&family=IBM+Plex+Sans:wght@400;500;600&display=swap');
:root { --bg:#0F1316; --surface:#171C21; --raise:#1E252B; --line:rgba(236,234,228,.10); --chalk:#ECEAE4;
  --steel:#8D98A3; --dim:#B4BCC4; --display:'Barlow Condensed','Arial Narrow',sans-serif; }
html, body, .stApp, :where(.stApp) :where(p, label, li, input, textarea, button, small, div, span) {
  font-family: 'IBM Plex Sans', system-ui, -apple-system, sans-serif; }
.stApp [data-testid="stIconMaterial"], .stApp [class*="material"] { font-family: 'Material Symbols Rounded' !important; }
header[data-testid="stHeader"] { background: transparent; }
.stAppDeployButton, [data-testid="stStatusWidget"] { display: none; }
.block-container { padding: 2.6rem 1rem 6.5rem 1rem; max-width: 760px; }
:focus-visible { outline: 2px solid var(--chalk) !important; outline-offset: 2px; }

/* ---- type ---- */
[data-testid="stMetricValue"], [data-testid="stMetricValue"] div { font-family: var(--display) !important; font-weight: 600; letter-spacing: .01em; font-variant-numeric: tabular-nums; }
[data-testid="stMetricLabel"] p { font-size: .8rem; color: var(--steel); }
[data-testid="stWidgetLabel"] p, .stSlider label p { font-size: .84rem; color: var(--dim); }
[data-testid="stCaptionContainer"] { color: var(--steel); line-height: 1.5; }
[data-testid="stExpander"] details { border: 1px solid var(--line); border-radius: 10px; background: var(--surface); }
[data-testid="stExpander"] summary p { font-weight: 500; font-size: .92rem; }
div[data-testid="stFileUploader"] section { padding: .7rem; border-radius: 10px; background: var(--surface); }
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primary"] p { color: var(--bg) !important; font-weight: 600; }
[data-testid="stBaseButton-primary"]:disabled { opacity: .45; }
.stButton button, .stDownloadButton button { border-radius: 10px; font-weight: 500; min-height: 2.75rem; }
[data-testid="stSlider"] { padding-top: .1rem; }
[data-baseweb="slider"] div[role="slider"] { width: 22px; height: 22px; }
[data-testid="stSegmentedControl"] button, [data-testid="stPills"] button { min-height: 2.5rem; }
[data-testid="stElementContainer"]:has([data-testid="stButtonGroup"]) { width: 100% !important; }
[data-testid="stButtonGroup"], [data-testid="stButtonGroup"] > div { width: 100%; max-width: none !important; }
[data-testid="stButtonGroup"] button[aria-checked="true"], [data-testid="stButtonGroup"] button[aria-pressed="true"] { background: var(--chalk) !important; border-color: var(--chalk) !important; }
[data-testid="stButtonGroup"] button[aria-checked="true"] *, [data-testid="stButtonGroup"] button[aria-pressed="true"] * { color: var(--bg) !important; font-weight: 600; }
[data-testid="stButtonGroup"] [role="radiogroup"] { width: 100%; flex-wrap: nowrap; }
[data-testid="stButtonGroup"] button { flex: 1 1 auto; min-width: 0; justify-content: center; white-space: nowrap; }
[class*="st-key-zone_pill"] [data-testid="stButtonGroup"] > div, [class*="st-key-zone_pill"] [role="radiogroup"], [class*="st-key-zone_pill"] [role="group"] {
  flex-wrap: nowrap !important; overflow-x: auto; scrollbar-width: none; gap: .4rem; }
[class*="st-key-zone_pill"] button { flex: 0 0 auto; }
[data-testid="stButtonGroup"] button { min-height: 2.6rem; }

/* ---- header ---- */
.stApp .app-title { font-family: var(--display) !important; font-size: 1.55rem !important; font-weight: 700; letter-spacing: .01em; margin: 0; line-height: 1; white-space: nowrap; }
.app-title .pulse { color: #F0624D; font-size: 1.15rem; margin-right: 4px; vertical-align: 2px; }
.app-sub { font-size: .76rem; color: var(--steel); margin: 0; line-height: 1.35; }
.sync-dot { display:inline-block; width:7px; height:7px; border-radius:50%; margin-right:6px; vertical-align: middle; }

/* keep marked column rows side by side on phones */
div[data-testid="stHorizontalBlock"]:has(.keep-row), div[data-testid="stHorizontalBlock"]:has([data-testid="stNumberInput"]) { flex-wrap: nowrap !important; gap: .6rem !important; }
div[data-testid="stHorizontalBlock"]:has(.keep-row) > div[data-testid="stColumn"], div[data-testid="stHorizontalBlock"]:has([data-testid="stNumberInput"]) > div[data-testid="stColumn"] { min-width: 0 !important; flex: 1 1 0 !important; }
div[data-testid="stHorizontalBlock"]:has([data-testid="stMetric"]) { flex-wrap: nowrap !important; gap: .5rem !important; }
div[data-testid="stHorizontalBlock"]:has([data-testid="stMetric"]) > div[data-testid="stColumn"] { min-width: 0 !important; flex: 1 1 0 !important; }
[data-testid="stMetricValue"] { font-size: 1.55rem !important; white-space: normal; }
[data-testid="stMetricLabel"] p { white-space: normal; line-height: 1.25; }
.keep-row { display:none; }

/* ---- tabs: thumb-reach bar at the bottom ---- */
div[data-testid="stTabs"] [role="tablist"] { position: fixed; left: 0; right: 0; bottom: 0; z-index: 999;
  background: rgba(15,19,22,.94); backdrop-filter: blur(10px); border-top: 1px solid var(--line);
  padding: 0 max(.5rem, calc((100vw - 760px) / 2 + .5rem)) env(safe-area-inset-bottom); gap: 0; justify-content: space-between; }
/* phones: Streamlit's floating "Manage app" button sits bottom-right, so keep the tabs clear of that corner */
@media (max-width: 640px) {
  div[data-testid="stTabs"] [role="tablist"] { padding-right: 4.4rem; }
  div[data-testid="stTabs"] [role="tablist"] [role="tab"] p { font-size: .95rem !important; letter-spacing: 0; }
}
div[data-testid="stTabs"] [role="tab"] { flex: 1 1 0; justify-content: center; height: 3.3rem; padding: 0; }
div[data-testid="stTabs"] [role="tab"] p { font-family: var(--display) !important; font-size: 1.15rem !important; font-weight: 600; letter-spacing: .03em; }
div[data-testid="stTabs"] [data-baseweb="tab-highlight"] { height: 3px; background: var(--chalk); top: 0; bottom: auto; }
div[data-testid="stTabs"] [data-baseweb="tab-panel"] { padding-top: .4rem; }
div[data-testid="stTabs"] [data-baseweb="tab-border"] { display: none; }
div[data-testid="stTabs"] [role="tab"][aria-selected="false"] p { color: var(--steel); }
[data-testid="stVerticalBlock"] { gap: .65rem; }
/* ---- race tab ---- */
.race-hero { border-top-color: #6FD39A; --zc: #6FD39A; }
.rc-big { font-family: var(--display) !important; font-size: 5.2rem; font-weight: 600; color: var(--chalk); line-height: .95; font-variant-numeric: tabular-nums; }
.rc-unit { font-size: 1.05rem; color: var(--dim); }
.rc-goal { display:grid; grid-template-columns: repeat(2, 1fr); gap: 8px; margin-top: 14px; }
.rc-goal div { background: var(--raise); border-radius: 10px; padding: 8px 10px; }
.rc-goal span { display:block; font-size: .68rem; text-transform: uppercase; letter-spacing: .08em; color: var(--steel); }
.rc-goal b { font-family: var(--display) !important; font-size: 1.15rem; font-weight: 600; color: var(--chalk); white-space: nowrap; }
.rc-status { margin-top: 12px; font-size: .82rem; color: var(--dim); }
.rc-tag { display:inline-block; font-size: .68rem; text-transform: uppercase; letter-spacing: .07em; color: #F2B84B;
  border: 1px solid rgba(242,184,75,.45); border-radius: 99px; padding: 1px 8px; margin-left: 6px; vertical-align: middle; font-weight: 600; }
.rc-now { background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 12px 14px 8px; }
.rc-now-h { font-size: .82rem; color: var(--dim); margin-bottom: 8px; }
.rc-sess { display:flex; align-items:center; gap: 12px; border-left: 4px solid var(--rc); background: var(--raise);
  border-radius: 4px 10px 10px 4px; padding: 10px 12px; margin-bottom: 8px; }
.rc-day { width: 4.6rem; font-size: .78rem; color: var(--steel); text-transform: uppercase; letter-spacing: .06em; flex: none; }
.rc-what { display:flex; justify-content: space-between; align-items: baseline; gap: 10px; flex: 1; flex-wrap: wrap; }
.rc-what b { font-size: .92rem; color: var(--chalk); font-weight: 600; }
.rc-what span { font-family: var(--display) !important; font-size: 1.25rem; font-weight: 600; color: var(--rc); }
.rc-how { background: var(--surface); border: 1px solid var(--line); border-top: 3px solid var(--rc); border-radius: 12px; padding: 12px 16px; margin-bottom: 10px; }
.rc-how-h { display:flex; justify-content: space-between; align-items: baseline; }
.rc-how-h b { font-family: var(--display) !important; font-size: 1.35rem; font-weight: 600; color: var(--rc); letter-spacing: .02em; }
.rc-how-h span { font-size: .76rem; color: var(--steel); }
.rc-how ul, .rc-rules { margin: 6px 0 0; padding-left: 1.1rem; color: var(--dim); font-size: .86rem; line-height: 1.6; }
.rc-rules li { margin-bottom: 6px; }
.rc-bars { display:flex; align-items: flex-end; gap: 4px; height: 150px; background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 12px 10px 8px; }
.rc-bar { flex: 1; height: 100%; display:flex; flex-direction: column; justify-content: flex-end; align-items: center; gap: 3px; min-width: 0; }
.rc-bar i { display:block; width: 100%; background: #6FD39A; border-radius: 3px 3px 0 0; }
.rc-bar i.easy { background: rgba(111,211,154,.4); }
.rc-bar i.race { background: #F2B84B; }
.rc-bar em { font-style: normal; font-size: .6rem; color: var(--dim); font-variant-numeric: tabular-nums; }
.rc-bar small { font-size: .58rem; color: var(--steel); }
.rc-bar.past { opacity: .45; }
.rc-bar.now small { color: var(--chalk); font-weight: 700; }
.rc-bar.now i { box-shadow: 0 0 0 2px var(--chalk); }
.rc-note { font-size: .74rem; color: var(--steel); margin: 6px 2px 0; }
.rc-week { display:flex; align-items: center; gap: 12px; flex-wrap: wrap; background: var(--surface); border: 1px solid var(--line);
  border-radius: 12px; padding: 10px 12px; margin-bottom: 6px; }
.rc-week.past { opacity: .5; }
.rc-week.now { background: var(--raise); border-color: #6FD39A; box-shadow: 0 0 0 1px #6FD39A; }
.rc-wk { width: 3.2rem; flex: none; }
.rc-wk b { display:block; font-family: var(--display) !important; font-size: 1.35rem; font-weight: 600; color: var(--chalk); line-height: 1.05; }
.rc-wk span { font-size: .72rem; color: var(--steel); }
.rc-body { display:grid; grid-template-columns: 1fr 1fr 1.6fr; gap: 8px; flex: 1; min-width: 0; font-size: .84rem; color: var(--chalk); }
.rc-body span { display:block; font-size: .64rem; text-transform: uppercase; letter-spacing: .07em; color: var(--steel); }
.rc-body b { color: #F2B84B; }
.rc-body .rc-tag { grid-column: 1 / -1; justify-self: start; margin: 0; }
.rc-split { display:grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.rc-split div { background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 10px 12px; }
.rc-split span { display:block; font-size: .7rem; text-transform: uppercase; letter-spacing: .07em; color: var(--steel); }
.rc-split b { display:block; font-family: var(--display) !important; font-size: 1.5rem; font-weight: 600; color: var(--chalk); line-height: 1.2; }
.rc-split small { font-size: .72rem; color: var(--dim); line-height: 1.3; display:block; }

/* ---- hero readout ---- */
.hero { background: var(--surface); border: 1px solid var(--line); border-top: 3px solid var(--zc, var(--chalk));
  border-radius: 14px; padding: 16px 18px 18px; margin: 10px 0 12px; }
.hero-zone { display:flex; align-items:center; gap:8px; font-size: .88rem; font-weight: 500; color: var(--dim); }
.hero-zone i { width: 10px; height: 10px; border-radius: 3px; background: var(--zc); display:inline-block; }
.hero-zone b { color: var(--chalk); font-weight: 600; }
.hero-row { display:flex; align-items: baseline; gap: 14px; flex-wrap: wrap; margin-top: 4px; }
.hero-value { font-family: var(--display) !important; font-size: 5.2rem; font-weight: 600; color: var(--chalk); line-height: .95; letter-spacing: -.01em; font-variant-numeric: tabular-nums; }
.hero-unit { font-size: 1.5rem; font-weight: 500; color: var(--steel); margin-left: 4px; letter-spacing: .01em; }
.hero-alt { font-family: var(--display) !important; font-size: 1.6rem; font-weight: 600; color: var(--zc, var(--chalk)); font-variant-numeric: tabular-nums; }
.hero-sub { font-size: .88rem; color: var(--dim); margin-top: 10px; line-height: 1.5; }
.hero-sub b { color: var(--chalk); font-weight: 600; font-variant-numeric: tabular-nums; }
.hero-chip { display:inline-block; padding: 3px 10px; border-radius: 6px; font-size: .78rem; font-weight: 500;
  background: var(--raise); color: var(--dim); margin: 10px 6px 0 0; }
.ribbon { position: relative; display:flex; gap: 3px; height: 8px; margin: 16px 0 6px; }
.ribbon span { flex: 1 1 0; border-radius: 2px; background: var(--c); opacity: .38; }
.ribbon span.on { opacity: 1; }
.ribbon .pin { position:absolute; top:-5px; width:3px; height:18px; margin-left:-1.5px; background: var(--chalk); border-radius: 2px; box-shadow: 0 0 0 2px var(--surface); }
.ribbon-lbl { display:flex; justify-content: space-between; font-size: .72rem; color: var(--steel); font-variant-numeric: tabular-nums; }

/* ---- notes ---- */
.conf { display:flex; gap:10px; align-items:flex-start; padding: 2px 0 2px 12px; margin: 4px 0 18px; font-size: .84rem; line-height: 1.5;
  color: var(--dim); border-left: 3px solid var(--cc, var(--steel)); }
.conf .dot { display:none; }
.conf b { color: var(--chalk); font-weight: 600; }
.conf small { color: var(--steel); font-size: .78rem; }
.conf-high { --cc: #6FD39A; } .conf-med { --cc: #F2B84B; } .conf-low { --cc: #F0624D; }

/* ---- zone ladder ---- */
.zone { display:flex; justify-content: space-between; align-items: center; gap: 12px; background: var(--surface);
  border-left: 4px solid var(--zc); border-radius: 4px 10px 10px 4px; padding: 10px 14px; margin-bottom: 6px; }
.zone.active { background: var(--raise); box-shadow: inset 0 0 0 1px var(--zc); }
.zone-name { font-size: .92rem; font-weight: 600; color: var(--chalk); }
.zone-desc { font-size: .76rem; color: var(--steel); margin-top: 1px; line-height: 1.35; }
.zone-right { text-align: right; white-space: nowrap; }
.zone-pace { font-family: var(--display) !important; font-size: 1.3rem; font-weight: 600; color: var(--chalk); font-variant-numeric: tabular-nums; letter-spacing: .01em; line-height: 1.15; }
.zone-hr { font-size: .74rem; color: var(--steel); font-variant-numeric: tabular-nums; }

.insight { background: var(--surface); border-left: 3px solid #5BB5E8; border-radius: 4px 10px 10px 4px;
  padding: 11px 14px; font-size: .88rem; color: var(--dim); margin: 4px 0 12px; line-height: 1.5; }
.insight b { color: var(--chalk); font-weight: 600; }
.section-h { font-family: var(--display) !important; font-size: 1.3rem; font-weight: 600; letter-spacing: .02em; color: var(--chalk); margin: 20px 0 8px; }
.empty { text-align:center; padding: 30px 18px; border: 1px dashed rgba(236,234,228,.22); border-radius: 12px; color: var(--steel); font-size: .9rem; line-height: 1.5; }
.empty b { color: var(--chalk); font-weight: 600; }

@media (max-width: 480px) {
  .hero-value { font-size: 4.6rem; }
  .block-container { padding-top: 2.4rem; }
}
@media (prefers-reduced-motion: reduce) { * { transition: none !important; animation: none !important; } }

/* ---- touch: bigger +/- steppers and inputs, readable disabled buttons ---- */
@media (pointer: coarse), (max-width: 640px) {
  [data-testid="stNumberInput"] input { min-height: 3rem; font-size: 1.05rem; }
  [data-testid="stNumberInput"] button { min-width: 2.9rem; min-height: 3rem; }
  [data-testid="stCheckbox"] label, [data-testid="stToggle"] label { min-height: 2.6rem; align-items: center; }
  [data-testid="stSelectbox"] [data-baseweb="select"] > div { min-height: 3rem; }
}
[data-testid="stBaseButton-primary"]:disabled, [data-testid="stBaseButton-primary"]:disabled p { background: var(--raise) !important; color: var(--dim) !important; opacity: 1; border-color: var(--line); }
</style>
"""

# Sun mode: brighter text and stronger edges for reading in direct sunlight (dark base kept).
SUN_CSS = """
<style>
:root { --steel:#D5DBE0; --dim:#F2F4F5; --line:rgba(236,234,228,.38); }
html, body, .stApp { font-weight: 500; }
[data-testid="stCaptionContainer"], [data-testid="stWidgetLabel"] p, [data-testid="stMetricLabel"] p { color: #F2F4F5 !important; }
[data-testid="stNumberInput"] > div > div, [data-baseweb="select"] > div, [data-baseweb="input"] { border: 1px solid rgba(236,234,228,.55) !important; }
.hero, .zone, .rc-now, .insight { border-color: rgba(236,234,228,.45); }
.stButton button, .stDownloadButton button { border: 1.5px solid #ECEAE4; }
.zone-desc, .zone-hr, .ribbon-lbl, .app-sub, .rc-note { color: #D5DBE0; }
</style>
"""


def _st_version() -> tuple[int, int]:
    try:
        parts = st.__version__.split(".")
        return int(parts[0]), int(parts[1])
    except Exception:
        return (1, 0)


_NEW_WIDTH_API = _st_version() >= (1, 50)
_WIDTH_CACHE: dict[str, dict] = {}


def full_width(fn=None) -> dict:
    """
    `use_container_width` is deprecated in modern Streamlit (replaced by width="stretch").
    Inspect the installed function so the same code runs on old and new versions.
    """
    name = getattr(fn, "__name__", "default")
    if name not in _WIDTH_CACHE:
        try:
            import inspect
            params = inspect.signature(fn).parameters if fn is not None else {}
        except (TypeError, ValueError):
            params = {}
        if fn is None:
            _WIDTH_CACHE[name] = {"width": "stretch"} if _NEW_WIDTH_API else {"use_container_width": True}
        elif _NEW_WIDTH_API and "width" in params:
            _WIDTH_CACHE[name] = {"width": "stretch"}
        elif "use_container_width" in params:
            _WIDTH_CACHE[name] = {"use_container_width": True}
        else:
            _WIDTH_CACHE[name] = {}
    return _WIDTH_CACHE[name]


def seg(label: str, options: list, key: str, default=None, fmt=None, hide_label: bool = False):
    default = options[0] if default is None or default not in options else default
    vis = "collapsed" if hide_label else "visible"
    if hasattr(st, "segmented_control"):
        v = st.segmented_control(label, options, default=default, key=key,
                                 format_func=fmt or str, label_visibility=vis)
        return v if v is not None else default
    return st.radio(label, options, index=options.index(default), horizontal=True, key=key,
                    format_func=fmt or str, label_visibility=vis)


def style_fig(fig: go.Figure, height: int = 360, legend: bool = True) -> go.Figure:
    fig.update_layout(
        height=height,
        margin=dict(l=4, r=4, t=42 if legend else 14, b=6),
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="IBM Plex Sans, system-ui, sans-serif", size=12, color="#B4BCC4"),
        dragmode=False,  # don't hijack scrolling on phones
        hoverlabel=dict(bgcolor="#0F1316", bordercolor="#2B343C", font_size=12),
        showlegend=legend,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, bgcolor="rgba(0,0,0,0)", font_size=11),
    )
    fig.update_xaxes(gridcolor="rgba(236,234,228,.07)", zeroline=False, fixedrange=True)
    fig.update_yaxes(gridcolor="rgba(236,234,228,.07)", zeroline=False, fixedrange=True)
    return fig


def show_chart(fig: go.Figure, key: str | None = None) -> None:
    st.plotly_chart(fig, config={"displayModeBar": False, "scrollZoom": False, "responsive": True},
                    key=key, **full_width(st.plotly_chart))


def zone_ribbon(zones: list[dict], hr: float | None, active_code: str | None) -> str:
    """Five-segment zone bar with a pin at `hr` (presentation only)."""
    lo, hi = zones[0]["lo_bpm"], zones[-1]["hi_bpm"]
    segs = "".join(f'<span class="{"on" if z["code"] == active_code else ""}" style="--c:{z["color"]}"></span>' for z in zones)
    pin = ""
    if hr is not None and hi > lo:
        # segments are equal width, so place the pin inside its own zone's slot
        z = zone_for_hr(zones, hr) or zones[0]
        i = zones.index(z)
        span = max(z["hi_bpm"] - z["lo_bpm"], 1)
        frac = min(max((hr - z["lo_bpm"]) / span, 0.0), 1.0) if (zone_for_hr(zones, hr) is not None) else 0.0
        pin = f'<div class="pin" style="left:{(i + frac) * 20:.1f}%"></div>'
    return (f'<div class="ribbon">{segs}{pin}</div>'
            f'<div class="ribbon-lbl"><span>{lo} bpm</span><span>{hi} bpm</span></div>')


def empty_state(title: str, body: str) -> None:
    st.markdown(f'<div class="empty"><b>{esc(title)}</b><br>{body}</div>', unsafe_allow_html=True)


def section(title: str) -> None:
    st.markdown(f'<div class="section-h">{esc(title)}</div>', unsafe_allow_html=True)


@st.cache_resource(show_spinner=False)
def _hydrate_once(slug: str, stamp: int = 0) -> dict:
    """Pull from GitHub and migrate legacy data. Runs again whenever the run index file on disk changes under us
    (`stamp`), e.g. a redeploy putting an older copy back, and only replaces the local copy if GitHub knows more."""
    store = ProfileStore(SLUG_TO_NAME[slug])
    return {"note": store.hydrate(refresh=True)}


def env_icon(m: dict) -> str:
    """🏠 indoor, 🌳 outdoor, ❔ unknown (legacy record with no GPS info)."""
    flag = m.get("is_indoor")
    if flag is None:
        return "❔"
    return "🏠" if flag else "🌳"


def run_label(m: dict) -> str:
    wx = m.get("weather") or {}
    wx_s = f" · {wx['temp_c']:.0f}°C" if wx.get("temp_c") is not None else ""
    env = env_icon(m)
    return f"{m['run_date']} {env} {m['distance_m'] / 1000:.2f} km · {sec_to_hms_str(m['duration_sec'])}{wx_s}"


def model_for_env(clean_all: pd.DataFrame, env_key: str, settings: dict, order: int | None = None,
                  lookback_days: int | None = MODEL_LOOKBACK_DAYS) -> tuple[dict | None, pd.DataFrame]:
    if clean_all.empty:
        return None, pd.DataFrame()
    env_df = clean_all[clean_all["is_indoor"] == (env_key == "Indoor")]
    if env_df.empty:
        return None, env_df
    if lookback_days:
        cutoff = env_df["time"].max() - timedelta(days=lookback_days)
        recent = env_df[env_df["time"] >= cutoff]
        env_df = recent if len(recent) >= 6 else env_df
    model = fit_hr_speed_model(env_df, order=order if order is not None else settings["model_order"],
                               weight_settled=bool(settings["weight_settled"]),
                               half_life_days=float(settings["half_life_days"]))
    return model, env_df


# ---------------------------------------------------------------------------
# Tab: Plan
# ---------------------------------------------------------------------------
def render_planner(ctx: dict) -> None:
    settings, zones, cal_points, clean_all = ctx["settings"], ctx["zones"], ctx["cal_points"], ctx["clean_all"]
    slug, eng = ctx["slug"], ctx["engineer"]

    c1, c2 = st.columns(2)
    with c1:
        env_key = seg("Where are you running?", ["Outdoor", "Indoor"], key=f"plan_env_{slug}", hide_label=True,
                      fmt=lambda o: "Outdoor (SG)" if o == "Outdoor" else "Indoor (air-con)")
    cal_envs = {str(p.get("env")) for p in cal_points}
    has_cal = len(cal_points) >= 2
    with c2:
        engine = seg("Model", ["Runs", "Calibration"], key=f"plan_src_{slug}", hide_label=True,
                     default="Calibration" if (has_cal and len(cal_envs) == 2) else "Runs",
                     fmt=lambda o: "My runs" if o == "Runs" else "Calibration")

    model, note, heat_model = None, "", None
    if engine == "Calibration":
        model = fit_calibration_model(cal_points, target_env=env_key,
                                      manual_heat_offset_bpm=float(settings["manual_heat_offset_bpm"]))
        if model is None:
            empty_state("No calibration yet", "Run a step test and extract its stages in <b>Calibrate</b>, or switch to <b>My runs</b>.")
            return
        heat_lbl = "measured" if model["heat_empirical"] else "estimated"
        note = f"Calibration · {model['n']} stages · outdoor heat offset {model['heat_offset_bpm']:+.0f} bpm ({heat_lbl})"
    else:
        if clean_all.empty:
            empty_state(f"Welcome, {ctx['profile']}!",
                        "Upload a <b>.fit</b>, <b>.tcx</b> or <b>.gpx</b> run with <b>Add runs</b> above to unlock personal HR pacing.")
            return
        model, env_df = model_for_env(clean_all, env_key, settings)
        if model is None:
            other = "Indoor" if env_key == "Outdoor" else "Outdoor"
            empty_state(f"No usable {env_key.lower()} runs yet",
                        f"Switch to {other}, upload a {env_key.lower()} run, or use <b>Calibration</b>, which can translate between environments.")
            return
        note = (f"{model['n_runs']} {env_key.lower()} run(s) · {env_df['run_date'].min()} → {env_df['run_date'].max()} · "
                f"recent runs weighted (half-life {settings['half_life_days']} d)")
        days_old = (pd.Timestamp.now(tz="UTC") - pd.to_datetime(env_df["time"], utc=True).max()).days
        if days_old >= 14:
            note += f" · last {env_key.lower()} run was {days_old} days ago, so this may be out of date"
        if env_key == "Outdoor":
            heat_model = fit_heat_model(model, ctx["meta_by_id"], float(settings["half_life_days"]))

    # ---- Conditions (personal heat model) ----
    if heat_model is not None:
        hs = heat_model["slope_bpm_per_c"]
        dp_key = f"plan_dew_{slug}"
        if dp_key not in st.session_state:
            st.session_state[dp_key] = float(round(heat_model["dew_ref"]))
        with st.expander(f"Conditions · dew point {st.session_state[dp_key]:.0f}°C · your heat cost {hs:.1f} bpm/°C"
                         + (" (rough)" if heat_model["p"] >= 0.1 else "")):
            cc1, cc2 = st.columns([3, 1.3], vertical_alignment="bottom")
            with cc2:
                if st.button("Use live", key=f"live_dp_{slug}", help="Fetch the current dew point near your last outdoor run", **full_width(st.button)):
                    loc = ctx["last_outdoor_loc"] or SG_LATLON
                    dp_now = fetch_current_dew_point(*loc)
                    if dp_now is not None:
                        st.session_state[dp_key] = float(round(max(8.0, min(28.0, dp_now))))
                        st.rerun()
                    else:
                        st.toast("Couldn't reach the weather service.")
            with cc1:
                st.slider("Expected dew point (°C)", 8.0, 28.0, step=1.0, key=dp_key)
            st.caption(f"Your baseline reflects ~{heat_model['dew_ref']:.0f}°C dew point (recent runs). "
                       f"Measured from {heat_model['n']} outdoor runs with weather data (90% range {max(heat_model['lo90'], 0):.1f}–{max(heat_model['hi90'], 0):.1f} bpm/°C). "
                       "SG evenings are typically 23–26°C dew point.")
        model = shift_model(model, hs * (st.session_state[dp_key] - heat_model["dew_ref"]))

    # ---- Calculator ----
    direction = seg("Calculator", ["pace", "hr"], key=f"solver_dir_{slug}", hide_label=True,
                    fmt=lambda o: "Pace from heart rate" if o == "pace" else "Heart rate from pace")
    env_label = "Outdoor (SG)" if env_key == "Outdoor" else "Indoor (air-con)"
    active_zone_code = None

    if direction == "pace":
        hr_key = f"target_hr_{slug}"
        lo_lim, hi_lim = int(settings["hr_rest"] + 40), int(settings["hr_max"])
        if hr_key not in st.session_state or not (lo_lim <= st.session_state[hr_key] <= hi_lim):
            st.session_state[hr_key] = int(np.clip(zones[1]["mid_bpm"], lo_lim, hi_lim))
        pill_key = f"zone_pill_{slug}"
        zmap = {z["code"]: z for z in zones}

        def _on_pill():
            code = st.session_state.get(pill_key)
            if code:
                st.session_state[hr_key] = int(np.clip(zmap[code]["mid_bpm"], lo_lim, hi_lim))

        def _on_slide():
            st.session_state[pill_key] = None

        if hasattr(st, "pills"):
            st.pills("Jump to zone", list(zmap), key=pill_key, on_change=_on_pill, label_visibility="collapsed",
                     format_func=lambda c: f"{c} {zmap[c]['name']}")
        else:
            pcols = st.columns(5)
            for col, z in zip(pcols, zones):
                if col.button(z["code"], key=f"preset_{z['code']}_{slug}"):
                    st.session_state[hr_key] = int(np.clip(z["mid_bpm"], lo_lim, hi_lim))
                    st.rerun()
        target_hr = st.slider("Target heart rate (bpm)", lo_lim, hi_lim, step=1, key=hr_key, on_change=_on_slide)
        v_mid, v_lo, v_hi = predict_speed_from_hr(model, target_hr)
        z = zone_for_hr(zones, target_hr)
        active_zone_code = z["code"] if z else None
        zc = z["color"] if z else COLORS["muted"]
        if v_mid and v_mid > 3:
            p_mid = speed_kmh_to_pace_sec(v_mid)
            if env_key == "Indoor":
                badge = f"Treadmill {v_mid:.1f} km/h"
            elif p_mid <= settings["cutoff_pace_sec"]:
                badge = "GPS-reliable pace"
            else:
                badge = "Slow-GPS zone: run by feel/HR"
            out_of_range = v_mid < model["v_min"] - 1.0 or v_mid > model["v_max"] + 1.0
            st.markdown(f"""
<div class="hero" style="--zc:{zc}">
  <div class="hero-zone"><i></i><span><b>{esc(z['code'] + ' ' + z['name'] if z else 'Below Z1')}</b> · {target_hr} bpm · {env_label}</span></div>
  <div class="hero-row"><div class="hero-value">{sec_to_pace_str(p_mid)}<span class="hero-unit">/km</span></div>
  <div class="hero-alt">{v_mid:.1f} km/h</div></div>
  {zone_ribbon(zones, target_hr, active_zone_code)}
  <div class="hero-sub">Typical window (about 2 days in 3) <b>{kmh_to_pace_str(v_hi)} – {kmh_to_pace_str(v_lo)} /km</b><br>{esc(z['feel'] if z else 'Walking / warm-up effort')}</div>
  <span class="hero-chip">{esc(badge)}</span>{'<span class="hero-chip">Extrapolated beyond your data</span>' if out_of_range else ''}
</div>""", unsafe_allow_html=True)
        else:
            st.warning("That heart rate is outside what this curve can predict. Try Smart Linear in Settings or add calibration stages.")
    else:
        unit = seg("Enter", ["pace", "speed"], key=f"pace_unit_{slug}", hide_label=True,
                   fmt=lambda o: "Pace (min/km)" if o == "pace" else "Speed (km/h)")
        if unit == "speed":
            v_in = float(st.number_input("Speed (km/h)", 4.0, 25.0, 10.9, 0.1, format="%.1f", key=f"pspd_{slug}"))
            tp = speed_kmh_to_pace_sec(v_in)
        else:
            c_p1, c_p2 = st.columns(2)
            with c_p1:
                p_min = st.number_input("Pace: minutes", 2, 12, 5, 1, key=f"pmin_{slug}")
            with c_p2:
                p_sec = st.number_input("Pace: seconds", 0, 59, 30, 5, key=f"psec_{slug}")
            tp = p_min * 60 + p_sec
            v_in = pace_sec_to_speed_kmh(tp)
        hr_mid, hr_lo, hr_hi = (float(a) for a in predict_hr_from_speed(model, v_in))
        z = zone_for_hr(zones, hr_mid)
        active_zone_code = z["code"] if z else None
        zc = z["color"] if z else COLORS["muted"]
        st.markdown(f"""
<div class="hero" style="--zc:{zc}">
  <div class="hero-zone"><i></i><span>Settled heart rate at <b>{sec_to_pace_str(tp)} /km</b> ({v_in:.1f} km/h) · {env_label}</span></div>
  <div class="hero-row"><div class="hero-value">{hr_mid:.0f}<span class="hero-unit">bpm</span></div>
  <div class="hero-alt">{esc(z['code'] + ' ' + z['name'] if z else 'Below Z1')}</div></div>
  {zone_ribbon(zones, hr_mid, active_zone_code)}
  <div class="hero-sub">Typical range <b>{hr_lo:.0f} – {hr_hi:.0f} bpm</b> (about 2 days in 3, day-to-day swing included)<br>{esc(z['feel'] if z else 'Very easy')}</div>
</div>""", unsafe_allow_html=True)

    cls, dot, title, msg = assess_model_confidence(model)
    st.markdown(f'<div class="conf {cls}"><span class="dot">{dot}</span><div><b>{esc(title)}</b>: {esc(msg)}<br>'
                f'<small>{esc(note)}</small></div></div>', unsafe_allow_html=True)

    # ---- Zone cards ----
    section(f"Your zones · {env_label}")
    cards = []
    for zz in zones:
        v_lo_z, _, _ = predict_speed_from_hr(model, zz["lo_bpm"])
        v_hi_z, _, _ = predict_speed_from_hr(model, zz["hi_bpm"])
        if v_lo_z and v_hi_z and v_lo_z > 3:
            main = f"{kmh_to_pace_str(v_hi_z)} – {kmh_to_pace_str(v_lo_z)} /km"
            sub = (f"{v_lo_z:.1f}–{v_hi_z:.1f} km/h · " if env_key == "Indoor" else "") + f"{zz['lo_bpm']}–{zz['hi_bpm']} bpm"
            if v_hi_z > model["v_max"] + 1.0 or v_lo_z < model["v_min"] - 1.0:
                sub += " · beyond your data, rough"
        else:
            main, sub = "Needs more data", f"{zz['lo_bpm']}–{zz['hi_bpm']} bpm"
        active = " active" if zz["code"] == active_zone_code else ""
        cards.append(f'<div class="zone{active}" style="--zc:{zz["color"]}"><div><div class="zone-name">{zz["code"]} · {esc(zz["name"])}</div>'
                     f'<div class="zone-desc">{esc(zz["feel"])}</div></div><div class="zone-right"><div class="zone-pace">{main}</div>'
                     f'<div class="zone-hr">{sub}</div></div></div>')
    st.markdown("".join(cards), unsafe_allow_html=True)

    if eng:
        st.divider()
        section("Engineering diagnostics")
        o = model["order"]
        c = model["coeffs"]
        if o == 1:
            latex = rf"\text{{HR}}(v) = {c[0]:.2f}\,v + {c[1]:.1f} \;\Longleftrightarrow\; \text{{HR}}(p) = {c[1]:.1f} + \frac{{{60 * c[0]:.0f}}}{{p}}"
        elif o == 2:
            latex = rf"\text{{HR}}(v) = {c[0]:.3f}\,v^2 + {c[1]:.2f}\,v + {c[2]:.1f}"
        elif o == 3:
            latex = r"\text{HR}(v) = f_{\text{iso}}(v),\; f' \ge 0 \;(\text{day-adjusted PAVA})"
        else:
            b2 = model["drift_bpm_per_min"]
            latex = rf"\text{{HR}}(v,t) = {c[0]:.2f}\,v {b2:+.2f}\,t + {c[1] - b2 * model['t_ref_min']:.1f}"
        st.latex(latex)
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Slope", f"{c[0]:.1f}" if o in (1, 4) else "non-lin", help="bpm per km/h")
        m2.metric("σ total", f"±{model['s_err']:.1f}", help="Typical prediction error incl. day-to-day swing (bpm)")
        m3.metric("Prior share", f"{100 * model.get('prior_share', 0):.0f}%", help="How much the slope leans on the physiological prior")
        m4.metric("Runs / bins", f"{model.get('n_runs', '—')} / {model['n']}")
        if not model.get("is_calibration"):
            st.caption(f"Within-run noise ±{model['s_within']:.1f} bpm · between-day baseline swing (τ) ±{model['tau']:.1f} bpm · "
                       f"fit R² {model['r2']:.2f} (with per-run baselines)")


# ---------------------------------------------------------------------------
# Tab: Insights
# ---------------------------------------------------------------------------
def render_curve(ctx: dict) -> None:
    settings, clean_all, cal_points, zones, slug = ctx["settings"], ctx["clean_all"], ctx["cal_points"], ctx["zones"], ctx["slug"]
    c1, c2 = st.columns([1.3, 1])
    with c1:
        env_key = seg("Environment", ["Outdoor", "Indoor"], key=f"curve_env_{slug}",
                      fmt=lambda o: "Outdoor" if o == "Outdoor" else "Indoor")
    with c2:
        x_mode = seg("X axis", ["pace", "speed"], key=f"curve_x_{slug}",
                     fmt=lambda o: "Pace" if o == "pace" else "Speed")
    model, df = model_for_env(clean_all, env_key, settings)
    if model is None:
        empty_state(f"No {env_key.lower()} data", "Upload runs in this environment to see your curve.")
        return
    cal_model = fit_calibration_model(cal_points, env_key, float(settings["manual_heat_offset_bpm"]))
    show_cal = st.checkbox("Overlay calibration curve", value=cal_model is not None, disabled=cal_model is None, key=f"curve_cal_{slug}")

    v_lo = max(5.5, min(model["v_min"], cal_model["v_min"] if (show_cal and cal_model) else 99) - 0.4)
    v_hi = min(22.0, max(model["v_max"], cal_model["v_max"] if (show_cal and cal_model) else 0) + 0.4)
    vg = np.linspace(v_lo, v_hi, 120)
    hr_g, lo_g, hi_g = predict_hr_from_speed(model, vg)
    X = (lambda v: 60.0 / np.asarray(v)) if x_mode == "pace" else (lambda v: np.asarray(v))

    age = (df["time"].max() - df["time"]).dt.total_seconds() / 86400.0
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=np.concatenate([X(vg), X(vg)[::-1]]), y=np.concatenate([hi_g, lo_g[::-1]]),
                             fill="toself", fillcolor="rgba(0,229,168,.10)", line=dict(width=0),
                             name="Typical day range", hoverinfo="skip"))
    fig.add_trace(go.Scattergl(
        x=X(df["speed_kmh"]), y=df["hr"], mode="markers", name="Clean 15 s bins",
        marker=dict(size=5, color=age, colorscale=[[0, "#ECEAE4"], [0.35, "#5BB5E8"], [1, "#2B343C"]],
                    cmin=0, cmax=max(float(age.max()), 1.0), opacity=0.7,
                    colorbar=dict(title=dict(text="days ago", side="right"), thickness=8, len=0.6, x=1.0)),
        customdata=np.stack([df["run_date"].astype(str), df["speed_kmh"].apply(kmh_to_pace_str)], axis=-1),
        hovertemplate="%{customdata[0]}<br><b>%{customdata[1]} /km</b> → %{y:.0f} bpm<extra></extra>",
    ))
    fig.add_trace(go.Scatter(x=X(vg), y=hr_g, mode="lines", line=dict(color=COLORS["accent"], width=3), name="Current fitness",
                             customdata=[kmh_to_pace_str(v) for v in vg],
                             hovertemplate="%{customdata} /km → %{y:.0f} bpm<extra>fit</extra>"))
    if show_cal and cal_model is not None:
        hc, _, _ = predict_hr_from_speed(cal_model, vg)
        fig.add_trace(go.Scatter(x=X(vg), y=hc, mode="lines", line=dict(color=COLORS["cal"], width=2.2, dash="dash"),
                                 name=f"Calibration ({env_key})", hoverinfo="skip"))
        pts = pd.DataFrame([p for p in cal_points if p.get("env") == env_key])
        if not pts.empty:
            fig.add_trace(go.Scatter(x=X(pts["speed_kmh"]), y=pts["hr"], mode="markers", name="Cal stages",
                                     marker=dict(color=COLORS["cal"], size=10, symbol="diamond", line=dict(color="#0F1316", width=1))))
    for z in zones[1:]:
        fig.add_hline(y=z["lo_bpm"], line_dash="dot", line_color="rgba(148,163,184,.22)",
                      annotation_text=z["code"], annotation_position="bottom right", annotation_font_color="rgba(148,163,184,.8)")
    if x_mode == "pace":
        if env_key == "Outdoor":
            fig.add_vline(x=settings["cutoff_pace_sec"] / 60.0, line_dash="dot", line_color="rgba(248,113,113,.5)",
                          annotation_text="GPS cutoff", annotation_position="top left", annotation_font_size=10)
        tick_v = np.arange(math.ceil(v_lo), math.floor(v_hi) + 1, 1.0)
        fig.update_xaxes(title="Pace (min/km), faster →", autorange="reversed",
                         tickvals=60.0 / tick_v, ticktext=[kmh_to_pace_str(v) for v in tick_v])
    else:
        fig.update_xaxes(title="Speed (km/h)")
    fig.update_yaxes(title="Heart rate (bpm)")
    show_chart(style_fig(fig, 430), key=f"curve_{slug}")
    st.caption("Brighter dots are more recent. Dots below the line mean a lower HR than usual at that pace (fitter, or a cooler day).")


def render_fitness(ctx: dict) -> None:
    settings, clean_all, zones, slug = ctx["settings"], ctx["clean_all"], ctx["zones"], ctx["slug"]
    meta_by_id = ctx["meta_by_id"]
    easy_hr, hard_hr = zones[1]["mid_bpm"], zones[3]["lo_bpm"]
    rows = []
    models = {}
    for env in ("Outdoor", "Indoor"):
        m, _ = model_for_env(clean_all, env, settings, order=1, lookback_days=None)
        if m is None:
            continue
        models[env] = m
        slope = m["coeffs"][0]
        for rid, info in m["run_intercepts"].items():
            if info["n"] < 8:
                continue
            meta = meta_by_id.get(rid, {})
            v_e = (easy_hr - info["a"]) / slope
            v_h = (hard_hr - info["a"]) / slope
            wx = meta.get("weather") or {}
            rows.append({
                "run_id": rid, "date": pd.Timestamp(info["time"]).tz_convert(app_tz()) if info["time"] else pd.NaT,
                "run_date": meta.get("run_date", ""), "env": env,
                "easy_pace": speed_kmh_to_pace_sec(v_e) / 60 if v_e > 4 else np.nan,
                "hard_pace": speed_kmh_to_pace_sec(v_h) / 60 if v_h > 4 else np.nan,
                "baseline": info["a"], "n": info["n"], "dew": wx.get("dew_c"), "hr_mean": info["hr_mean"],
            })
    if not rows:
        empty_state("Not enough data yet", "Fitness trends appear once you have a few runs with at least 2 minutes of steady running.")
        return
    tr = pd.DataFrame(rows).sort_values("date").reset_index(drop=True)

    # Outdoor runs: take the weather out, so a hot month is not mistaken for lost fitness.
    hm_trend = fit_heat_model(models.get("Outdoor"), meta_by_id, float(settings["half_life_days"]))
    tr["easy_adj"] = tr["easy_pace"]
    adjusted = False
    if hm_trend is not None and hm_trend["p"] < 0.2:
        out_mask = (tr["env"] == "Outdoor") & tr["dew"].notna()
        slope_o = models["Outdoor"]["coeffs"][0]
        a_adj = tr.loc[out_mask, "baseline"] - hm_trend["slope_bpm_per_c"] * (tr.loc[out_mask, "dew"].astype(float) - hm_trend["dew_ref"])
        v_adj = (easy_hr - a_adj) / slope_o
        tr.loc[out_mask, "easy_adj"] = np.where(v_adj > 4, 60.0 / v_adj, np.nan)
        adjusted = bool(out_mask.any())

    # Insight: recent vs earlier within the same environment
    main_env = tr["env"].value_counts().idxmax()
    e = tr[tr["env"] == main_env].dropna(subset=["easy_adj"])
    if len(e) >= 6:
        # only runs whose own heart rate was near the easy zone: far-away runs are extrapolated
        used = e[(e["hr_mean"] - easy_hr).abs() <= 25]
        e = used if len(used) >= 6 else e
        res = trend_change(e["easy_adj"].iloc[-8:-3], e["easy_adj"].iloc[-3:])
        wx_note = " (weather taken out)" if adjusted and main_env == "Outdoor" else ""
        rng = f"{res['low_sec']:+.0f} to {res['high_sec']:+.0f} s/km" if res["verdict"] != "not enough data" else ""
        if res["verdict"] == "faster":
            msg = (f"Your last 3 {main_env.lower()} runs project <b>{res['diff_sec']:.0f} s/km faster</b> at {easy_hr} bpm "
                   f"than the runs before them{wx_note}. The margin of uncertainty ({rng}) stays above zero.")
        elif res["verdict"] == "slower":
            msg = (f"Your last 3 {main_env.lower()} runs are <b>{-res['diff_sec']:.0f} s/km slower</b> at {easy_hr} bpm than before{wx_note} "
                   f"(margin {rng}). That's often fatigue or poor sleep, not lost fitness.")
        elif res["verdict"] == "no clear change":
            msg = (f"No clear change in aerobic efficiency at {easy_hr} bpm over your recent {main_env.lower()} runs{wx_note}: "
                   f"the margin of uncertainty ({rng}, positive = faster) includes zero.")
        else:
            msg = f"Log more {main_env.lower()} runs to unlock trend insights."
    else:
        msg = f"Not enough data yet: log {6 - len(e)} more {main_env.lower()} run(s) to unlock trend insights."
    st.markdown(f'<div class="insight">{msg}</div>', unsafe_allow_html=True)

    fig = go.Figure()
    for env, color, sym in (("Outdoor", COLORS["outdoor"], "circle"), ("Indoor", COLORS["indoor"], "square")):
        s = tr[tr["env"] == env]
        if s.empty:
            continue
        fig.add_trace(go.Scatter(
            x=s["date"], y=s["easy_pace"], mode="markers", name=f"{env} @ {easy_hr} bpm",
            marker=dict(color=color, size=8, symbol=sym, opacity=0.85),
            customdata=np.stack([s["run_date"], s["easy_pace"].apply(lambda p: sec_to_pace_str(p * 60)),
                                 s["dew"].apply(lambda d: f"{d:.0f}°C dew" if d is not None and np.isfinite(d) else "")], axis=-1),
            hovertemplate="%{customdata[0]}<br><b>%{customdata[1]} /km</b> @ " + str(easy_hr) + " bpm<br>%{customdata[2]}<extra></extra>",
        ))
        if len(s) >= 4:
            trend = s["easy_pace"].rolling(5, min_periods=2, center=True).median()
            fig.add_trace(go.Scatter(x=s["date"], y=trend, mode="lines", line=dict(color=color, width=2.5),
                                     name=f"{env} trend", hoverinfo="skip"))
    ys = tr["easy_pace"].dropna()
    if not ys.empty:
        lo, hi = ys.min() - 0.1, ys.max() + 0.1
        ticks = np.arange(math.floor(lo * 4) / 4, hi + 0.25, 0.25)
        fig.update_yaxes(autorange="reversed", tickvals=ticks, ticktext=[sec_to_pace_str(t * 60) for t in ticks],
                         title=f"Pace at {easy_hr} bpm (Z2): higher = faster")
    show_chart(style_fig(fig, 340), key=f"fit_{slug}")

    # Personal heat cost
    hm = fit_heat_model(models.get("Outdoor"), meta_by_id, float(settings["half_life_days"]))
    section("Personal heat cost")
    if hm is None:
        n_wx = sum(1 for m in meta_by_id.values() if (m.get("weather") or {}).get("dew_c") is not None and not m.get("is_indoor"))
        st.caption(f"Needs 6+ outdoor runs with weather data across different conditions ({n_wx} so far). "
                   "Weather is fetched automatically on upload, or use **Fill missing weather** in Data.")
    else:
        hs = hm["slope_bpm_per_c"]
        slope = models["Outdoor"]["coeffs"][0]
        sec_cost = (speed_kmh_to_pace_sec(10.0 - hs / slope) - speed_kmh_to_pace_sec(10.0)) if hs > 0 else 0.0
        weak = ("" if hm["p"] < 0.1 else
                " <b>Weak evidence</b>: the true figure could be close to zero, so treat it as a rough guide.")
        st.markdown(f'<div class="insight">Each <b>+1°C of dew point</b> adds about <b>{hs:.1f} bpm</b> at the same pace '
                    f'(90% range {max(hm["lo90"], 0):.1f} to {max(hm["hi90"], 0):.1f}), '
                    f'or about <b>{sec_cost:.0f} s/km</b> slower at the same HR. From {hm["n"]} outdoor runs, r = {hm["r"]:.2f}.{weak}</div>',
                    unsafe_allow_html=True)
        pts = hm["points"]
        fig_h = go.Figure()
        fig_h.add_trace(go.Scatter(x=pts["dew"], y=pts["a"], mode="markers", marker=dict(color=COLORS["outdoor"], size=8),
                                   name="Run baseline", hovertemplate="dew %{x:.1f}°C → baseline %{y:.0f}<extra></extra>"))
        dx = np.linspace(pts["dew"].min(), pts["dew"].max(), 20)
        fig_h.add_trace(go.Scatter(x=dx, y=hm["intercept"] + hm["raw_slope"] * dx, mode="lines",
                                   line=dict(color=COLORS["warn"], width=2), name="Heat trend", hoverinfo="skip"))
        fig_h.update_xaxes(title="Dew point (°C)")
        fig_h.update_yaxes(title="HR baseline (bpm at 0 km/h)")
        show_chart(style_fig(fig_h, 260, legend=False), key=f"heat_{slug}")

    if ctx["engineer"]:
        st.dataframe(tr.assign(
            easy=tr["easy_pace"].apply(lambda p: sec_to_pace_str(p * 60)),
            hard=tr["hard_pace"].apply(lambda p: sec_to_pace_str(p * 60)),
        )[["run_date", "env", "easy", "hard", "baseline", "n", "dew"]].rename(columns={
            "run_date": "Date", "env": "Env", "easy": f"@{easy_hr}", "hard": f"@{hard_hr}",
            "baseline": "Baseline", "n": "Bins", "dew": "Dew °C"}).round(1), hide_index=True, **full_width(st.dataframe))


def render_run_detail(ctx: dict) -> None:
    store, meta, settings, zones, slug = ctx["store"], ctx["meta"], ctx["settings"], ctx["zones"], ctx["slug"]
    if not meta:
        empty_state("No runs yet", "Upload a run to see its breakdown.")
        return
    opts = {run_label(m): m for m in reversed(meta)}
    label = st.selectbox("Run", list(opts.keys()), key=f"detail_pick_{slug}", label_visibility="collapsed")
    m = opts[label]
    g = store.load_run(m["run_id"]).sort_values("elapsed_sec").reset_index(drop=True)
    if g.empty:
        st.warning("Run data missing.")
        return
    g["speed_kmh"] = g["speed_ms"] * 3.6
    env = "Indoor" if m.get("is_indoor") else "Outdoor"
    bm = resolve_benchmark(ctx["cal_points"], ctx["clean_all"], settings, env)
    b0 = bm["b0_in"] if env == "Indoor" else bm["b0_out"]

    dist_km = m["distance_m"] / 1000
    wx = m.get("weather") or {}
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Distance", f"{dist_km:.2f} km")
    c2.metric("Time", sec_to_hms_str(m["duration_sec"]))
    c3.metric("Avg pace", sec_to_pace_str(m["duration_sec"] / dist_km) if dist_km > 0.2 else "--:--")
    c4.metric("Avg HR", fmt_num(m.get("avg_hr"), ".0f"))
    if wx.get("dew_c") is not None or m.get("elev_gain_m"):
        bits = []
        if wx.get("dew_c") is not None:
            bits.append(f"{wx['temp_c']}°C · RH {wx['rh_pct']:.0f}% · dew point {wx['dew_c']}°C (<b>{dew_point_label(wx['dew_c'])}</b>)")
        if m.get("elev_gain_m"):
            bits.append(f"⛰️ +{m['elev_gain_m']:.0f} m")
        st.markdown(f'<div class="insight">{" &nbsp;·&nbsp; ".join(bits)}</div>', unsafe_allow_html=True)

    t_min = g["elapsed_sec"] / 60
    spd = g["speed_kmh"].rolling(15, min_periods=3, center=True).median()
    pace_min = (60.0 / spd).where(spd > 4.0)
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    for z in zones:
        fig.add_hrect(y0=z["lo_bpm"], y1=z["hi_bpm"], fillcolor=z["color"], opacity=0.06, line_width=0)
    fig.add_trace(go.Scatter(x=t_min, y=g["hr"], name="HR", line=dict(color=COLORS["hr"], width=1.8),
                             hovertemplate="%{y:.0f} bpm<extra></extra>"), secondary_y=False)
    fig.add_trace(go.Scatter(x=t_min, y=pace_min, name="Pace", line=dict(color=COLORS["pace"], width=1.6),
                             customdata=[sec_to_pace_str(p * 60) if np.isfinite(p) else "" for p in pace_min],
                             hovertemplate="%{customdata} /km<extra></extra>"), secondary_y=True)
    fig.add_trace(go.Scatter(x=t_min, y=np.where(spd > 4, bm["slope"] * spd + b0, np.nan), name="Expected HR",
                             line=dict(color=COLORS["cal"], width=1.4, dash="dot"),
                             hovertemplate="exp %{y:.0f}<extra></extra>"), secondary_y=False)
    pv = pace_min.dropna()
    if not pv.empty:
        lo, hi = pv.quantile(0.02), pv.quantile(0.98)
        ticks = np.arange(math.floor(lo * 2) / 2, hi + 0.5, 0.5)
        fig.update_yaxes(secondary_y=True, range=[hi + 0.2, lo - 0.2], showgrid=False,
                         tickvals=ticks, ticktext=[sec_to_pace_str(t * 60) for t in ticks], title="Pace")
    fig.update_yaxes(title="HR (bpm)", secondary_y=False)
    fig.update_xaxes(title="Elapsed (min)")
    fig.update_layout(hovermode="x unified")
    show_chart(style_fig(fig, 320), key=f"detail_chart_{slug}")

    if not m.get("is_indoor") and g["lat"].notna().any():
        gg = g.dropna(subset=["lat", "lon"]).iloc[::3]
        Map = getattr(go, "Scattermap", None) or go.Scattermapbox
        fm = go.Figure(Map(lat=gg["lat"], lon=gg["lon"], mode="markers",
                           marker=dict(size=6, color=gg["hr"], colorscale="Turbo", cmin=zones[0]["lo_bpm"], cmax=settings["hr_max"],
                                       colorbar=dict(title="bpm", thickness=8)),
                           hovertemplate="%{marker.color:.0f} bpm<extra></extra>"))
        center = dict(lat=float(gg["lat"].mean()), lon=float(gg["lon"].mean()))
        span = max(gg["lat"].max() - gg["lat"].min(), gg["lon"].max() - gg["lon"].min(), 1e-3)
        zoom = float(np.clip(np.log2(360 / span) - 1.2, 10, 17))
        if Map is go.Scattermapbox:
            fm.update_layout(mapbox=dict(style="carto-darkmatter", center=center, zoom=zoom))
        else:
            fm.update_layout(map=dict(style="carto-darkmatter", center=center, zoom=zoom))
        fm.update_layout(height=300, margin=dict(l=0, r=0, t=0, b=0), paper_bgcolor="rgba(0,0,0,0)")
        st.plotly_chart(fm, config={"displayModeBar": False, "scrollZoom": False}, key=f"map_{slug}", **full_width(st.plotly_chart))

    splits = compute_splits(g, lambda v: bm["slope"] * v + b0)
    if not splits.empty:
        section("Splits vs expected HR")
        st.dataframe(splits.rename(columns={"km": "km", "pace": "Pace", "speed_kmh": "km/h", "hr": "HR",
                                            "exp_hr": "Exp", "delta": "Δ", "cadence": "Cad", "elev_d": "Elev Δ"}),
                     hide_index=True, **full_width(st.dataframe),
                     column_config={"Δ": st.column_config.NumberColumn(format="%+.1f")})


# ---------------------------------------------------------------------------
# Tab: Calibrate
# ---------------------------------------------------------------------------
def render_calibrate(ctx: dict) -> None:
    store, settings, cal_points, meta, slug, eng = ctx["store"], ctx["settings"], ctx["cal_points"], ctx["meta"], ctx["slug"], ctx["engineer"]
    st.caption("Hold a locked speed for 5-minute stages so your heart rate fully settles. This removes HR lag and GPS wobble, "
               "and measures your real air-con vs outdoor heat penalty.")

    with st.expander("How to run a 25-minute calibration", expanded=not cal_points):
        st.markdown("""
**Rule #1:** hold a steady pace and let HR settle. Never chase a heart-rate number.

1. **Treadmill, 1% incline, air-con:** 5 min easy, then **4 × 5 min stages back-to-back** (e.g. `9.5 → 10.5 → 11.5 → 12.5 km/h`).
2. **400 m track, evening:** 5 min easy, then **3 × 5 min stages** (e.g. `6:00`, `5:15`, `4:50 /km` = `2:24`, `2:06`, `1:56` per lap).
3. **Upload the run → extract below →** type the exact treadmill or lap speeds into *Verified km/h* → Add.

*Tip:* do both sessions within ~2 weeks so fitness is comparable. Then the gap between the lines **is** your heat cost.
""")

    cal = fit_calibration_model(cal_points, "Outdoor", float(settings["manual_heat_offset_bpm"]))
    if cal is not None:
        slope = cal["coeffs"][0]
        heat = cal["heat_offset_bpm"]
        v_ref = max(8.0, cal["x_mean"])
        penalty = speed_kmh_to_pace_sec(max(5.0, v_ref - heat / max(slope, 4.0))) - speed_kmh_to_pace_sec(v_ref)
        h1, h2, h3 = st.columns(3)
        h1.metric("Heat cost", f"{heat:+.0f} bpm", delta="measured" if cal["heat_empirical"] else "estimated", delta_color="off")
        h2.metric("Heat slowdown", f"+{max(0, int(round(penalty)))} s/km")
        h3.metric("Slope" if eng else "Stages", f"{slope:.1f}" if eng else f"{cal['n']}")

        cdf = pd.DataFrame(cal_points)
        cdf["speed_kmh"] = pd.to_numeric(cdf["speed_kmh"], errors="coerce")
        cdf["hr"] = pd.to_numeric(cdf["hr"], errors="coerce")
        vg = np.linspace(max(6.5, cal["v_min"] - 0.8), min(19.0, cal["v_max"] + 0.8), 80)
        fig = go.Figure()
        for env, color, sym, b0 in (("Indoor", COLORS["indoor"], "circle", cal["b0_indoor"]),
                                    ("Outdoor", COLORS["outdoor"], "diamond", cal["b0_outdoor"])):
            pts = cdf[cdf["env"] == env]
            dash = "solid" if (env == "Indoor" or cal["heat_empirical"]) else "dash"
            fig.add_trace(go.Scatter(x=60 / vg, y=b0 + slope * vg, mode="lines", name=env,
                                     line=dict(color=color, width=2.5, dash=dash), hoverinfo="skip"))
            if not pts.empty:
                fig.add_trace(go.Scatter(x=60 / pts["speed_kmh"], y=pts["hr"], mode="markers", showlegend=False,
                                         marker=dict(color=color, size=11, symbol=sym, line=dict(color="#0F1316", width=1)),
                                         customdata=pts["speed_kmh"].apply(kmh_to_pace_str),
                                         hovertemplate=env + ": <b>%{customdata} /km</b> → %{y:.0f} bpm<extra></extra>"))
        tick_v = np.arange(math.ceil(vg[0]), math.floor(vg[-1]) + 1)
        fig.update_xaxes(title="Pace (min/km), faster →", autorange="reversed", tickvals=60 / tick_v,
                         ticktext=[kmh_to_pace_str(v) for v in tick_v])
        fig.update_yaxes(title="Settled HR (bpm)")
        show_chart(style_fig(fig, 320), key=f"cal_chart_{slug}")

    with st.expander("Extract stages from an uploaded run", expanded=(len(cal_points) < 2 and bool(meta))):
        if not meta:
            st.caption("Upload your step-test run with Add runs first.")
        else:
            opts = {run_label(m): m for m in reversed(meta)}
            pick = opts[st.selectbox("Step-test run", list(opts.keys()), key=f"cal_pick_{slug}")]
            rs = store.load_run(pick["run_id"]).sort_values("elapsed_sec").copy()
            rs["t"] = rs["elapsed_sec"] / 60
            rs["speed_kmh"] = rs["speed_ms"] * 3.6
            c1, c2 = st.columns(2)
            with c1:
                wu = st.number_input("Warm-up (min)", 0.0, 30.0, 5.0, 0.5, key=f"cal_wu_{slug}")
                n_st = st.number_input("Stages", 1, 8, 4, 1, key=f"cal_n_{slug}")
            with c2:
                dur = st.number_input("Stage length (min)", 2.0, 15.0, 5.0, 0.5, key=f"cal_dur_{slug}")
                trim = st.number_input("Ignore first (min/stage)", 0.5, 5.0, 2.0, 0.5, key=f"cal_trim_{slug}")
            env = seg("Environment", ["Indoor", "Outdoor"], key=f"cal_env_{slug}",
                      default="Indoor" if pick.get("is_indoor") else "Outdoor")

            fig = make_subplots(specs=[[{"secondary_y": True}]])
            fig.add_trace(go.Scatter(x=rs["t"], y=rs["hr"], name="HR", line=dict(color=COLORS["hr"], width=2)), secondary_y=False)
            fig.add_trace(go.Scatter(x=rs["t"], y=rs["speed_kmh"].rolling(10, min_periods=1, center=True).median(),
                                     name="Watch km/h", line=dict(color=COLORS["pace"], width=1.4, dash="dot")), secondary_y=True)
            rows = []
            for k in range(int(n_st)):
                t0 = wu + k * dur
                ts, t1 = t0 + min(trim, dur - 0.5), t0 + dur
                s = rs[(rs["t"] >= ts) & (rs["t"] <= t1)]
                if s.empty or s["hr"].dropna().empty:
                    continue
                med_v = float(s["speed_kmh"].median()) if s["speed_kmh"].notna().any() else 10.0
                hrs = s.dropna(subset=["hr"])
                drift = float(np.polyfit(hrs["t"], hrs["hr"], 1)[0]) if len(hrs) >= 5 and hrs["t"].std() > 0 else np.nan
                settled = np.isfinite(drift) and abs(drift) <= 1.0
                fig.add_vrect(x0=ts, x1=t1, fillcolor="rgba(0,229,168,.16)" if settled else "rgba(251,191,36,.16)",
                              line_width=0, annotation_text=f"S{k + 1}", annotation_position="top left")
                rows.append({"Use": True, "Stage": f"S{k + 1} ({ts:.1f}–{t1:.1f}m)", "Watch km/h": round(med_v, 2),
                             "Verified km/h": round(med_v, 2), "Settled HR": round(float(hrs["hr"].mean()), 1),
                             "HR drift": round(drift, 2) if np.isfinite(drift) else None, "Env": env})
            fig.update_yaxes(title_text="HR", secondary_y=False)
            fig.update_yaxes(title_text="km/h", secondary_y=True, showgrid=False)
            fig.update_xaxes(title="Elapsed (min)")
            show_chart(style_fig(fig, 250), key=f"cal_ext_{slug}")

            if rows:
                st.caption("Green windows are settled (HR drift ≤ 1 bpm/min); amber ones are still climbing, so consider a longer stage or a later window. "
                           "Set **Verified km/h** to your treadmill display or track lap speed.")
                edited = st.data_editor(pd.DataFrame(rows), hide_index=True, key=f"cal_editor_{slug}_{pick['run_id']}", **full_width(st.data_editor),
                                        column_config={
                                            "Use": st.column_config.CheckboxColumn(width="small"),
                                            "Stage": st.column_config.TextColumn(disabled=True),
                                            "Watch km/h": st.column_config.NumberColumn(disabled=True, format="%.2f"),
                                            "Verified km/h": st.column_config.NumberColumn(min_value=4.0, max_value=24.0, step=0.1, format="%.2f"),
                                            "Settled HR": st.column_config.NumberColumn(min_value=70.0, max_value=225.0, step=0.5, format="%.1f"),
                                            "HR drift": st.column_config.NumberColumn("Drift bpm/min", disabled=True, format="%+.2f"),
                                            "Env": st.column_config.SelectboxColumn(options=["Indoor", "Outdoor"]),
                                        })
                if st.button("Add checked stages", type="primary", key=f"cal_add_{slug}", **full_width(st.button)):
                    chosen = edited[edited["Use"].fillna(False).astype(bool)]
                    new_pts = list(cal_points)
                    for _, r in chosen.iterrows():
                        v = float(r["Verified km/h"])
                        new_pts.append({"date": pick["run_date"], "env": str(r["Env"]), "speed_kmh": round(v, 2),
                                        "pace": kmh_to_pace_str(v), "hr": round(float(r["Settled HR"]), 1),
                                        "note": f"{r['Stage']} · {pick['file_name']}"})
                    msg = store.save_calibration(new_pts)
                    st.session_state["flash"] = f"Added {len(chosen)} stage(s): {msg}"
                    st.rerun()
            else:
                st.warning("No data fell inside those windows. Check the warm-up and stage length.")

    section("Saved calibration stages")
    base = pd.DataFrame(cal_points) if cal_points else pd.DataFrame(columns=["date", "env", "speed_kmh", "hr", "note"])
    for col in ["date", "env", "speed_kmh", "hr", "note"]:
        if col not in base.columns:
            base[col] = None
    edited_tbl = st.data_editor(
        base[["date", "env", "speed_kmh", "hr", "note"]], num_rows="dynamic", hide_index=True,
        key=f"cal_table_{slug}", **full_width(st.data_editor),
        column_config={
            "date": st.column_config.TextColumn("Date", default=datetime.now(timezone.utc).strftime("%Y-%m-%d")),
            "env": st.column_config.SelectboxColumn("Env", options=["Indoor", "Outdoor"], default="Indoor", required=True),
            "speed_kmh": st.column_config.NumberColumn("km/h", min_value=4.0, max_value=24.0, step=0.1, format="%.2f", required=True),
            "hr": st.column_config.NumberColumn("HR", min_value=70.0, max_value=225.0, step=0.5, format="%.1f", required=True),
            "note": st.column_config.TextColumn("Note", default="Manual entry"),
        })
    b1, b2 = st.columns([2, 1])
    with b1:
        if st.button("💾 Save changes", type="primary", key=f"cal_save_{slug}", **full_width(st.button)):
            pts = []
            for _, r in edited_tbl.iterrows():
                if pd.isna(r["speed_kmh"]) or pd.isna(r["hr"]):
                    continue
                v = float(r["speed_kmh"])
                pts.append({"date": str(r["date"]) if pd.notna(r["date"]) else datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                            "env": str(r["env"]) if pd.notna(r["env"]) else "Indoor", "speed_kmh": round(v, 2),
                            "pace": kmh_to_pace_str(v), "hr": round(float(r["hr"]), 1),
                            "note": str(r["note"]) if pd.notna(r["note"]) else ""})
            st.session_state["flash"] = store.save_calibration(pts)
            st.rerun()
    with b2:
        with st.popover("🗑️ Clear all", disabled=not cal_points, **full_width(st.popover)):
            st.write("Delete every calibration stage for this runner?")
            if st.button("Yes, clear", type="primary", key=f"cal_clear_{slug}"):
                st.session_state["flash"] = store.save_calibration([])
                st.rerun()


# ---------------------------------------------------------------------------
# Everything beyond the chosen workout that the coach prompt includes
# ---------------------------------------------------------------------------
def _one_line(text: Any) -> str:
    return " ".join(str(text if text is not None and text == text else "").split())


def _coach_log(name: str, since: str | None = None, until: str = "9999") -> list[dict]:
    """A daily log or the experiment cards, oldest first. `since` and `until` limit dated entries."""
    entries = load_log(DATA_ROOT / OWNER.lower() / name)
    if since is None:
        return entries
    return sorted((e for e in entries if since <= e["date"] <= until), key=lambda e: e["date"])


def coach_pain(since: str, until: str = "9999") -> list[str]:
    gone = {True: "gone by next morning", False: "still there next morning", None: "next morning not recorded"}
    out = []
    for e in _coach_log("pain_log.json", since, until):
        line = f"  - {e['date']}: pain {e['pain']}/10"
        if e["pain"]:
            km = f", from km {e['start_km']:g}" if e.get("start_km") is not None else ""
            line += f", {_one_line(e['where'])}{km}, {gone[e.get('gone_next_morning')]}"
        if e.get("shoes"):
            line += f", shoes: {_one_line(e['shoes'])}"
        out.append(line)
    return out


def coach_morning(since: str, until: str = "9999") -> list[str]:
    return [f"  - {e['date']}: soreness {e['soreness']}/10, slept {e['hours_slept']:g} h, "
            f"tiredness {e['tiredness']}/10" for e in _coach_log("morning_log.json", since, until)]


def coach_rehab(since: str, until: str = "9999") -> list[str]:
    entries = _coach_log("rehab_log.json", since, until)
    done = {e["exercise"].casefold() for e in entries}
    out = ["  Prescribed by my physio: " + ", ".join(
        name + ("" if name.casefold() in done else " (none logged)") for name in PHYSIO_EXERCISES) + "."]
    for e in entries:
        weight = f"{e['weight_kg']:g} kg" if e.get("weight_kg") is not None else "body weight"
        note = f", note: {_one_line(e['notes'])}" if e.get("notes") else ""
        out.append(f"  - {e['date']}: {_one_line(e['exercise'])} {e['sets']}×{e['reps']} ({weight}){note}")
    return out


def coach_experiments(today: date) -> list[str]:
    out = []
    for c in _coach_log("experiments.json"):
        if not c.get("started"):
            state = "not started"
        else:
            end = date.fromisoformat(c["started"]) + timedelta(weeks=c["weeks"], days=-1)
            state = f"{'running' if end >= today else 'finished'}, {c['started']} to {end.isoformat()}"
        out.append(f"  - [{state}] Question: {_one_line(c['question'])} | Changing: {_one_line(c['change'])} | "
                   f"Measured by: {_one_line(c['measure'])} | Planned length: {c['weeks']} week(s) | "
                   f"Smallest difference that matters: {_one_line(c['smallest_difference'])}")
    return out


def coach_running(today: date) -> list[str]:
    """The last 8 weeks, including weeks with nothing recorded."""
    history, saved = dashboard_runs()
    runs = [m for m in combine_runs(history, saved) if m.get("sport") != "walking"]
    if not runs:
        return []
    when = lambda m: date.fromisoformat(local_date_str(m["start_time_utc"]))  # noqa: E731
    monday = today - timedelta(days=today.weekday())
    weeks = [monday - timedelta(weeks=i) for i in range(7, -1, -1)]
    by_week: dict[date, list[dict]] = {w: [] for w in weeks}
    for m in runs:
        day = when(m)
        week = day - timedelta(days=day.weekday())
        if week in by_week:
            by_week[week].append(m)
    longest = {w: max(ms, key=lambda m: m["distance_m"]) for w, ms in by_week.items() if ms}
    cadence = _long_run_cadence(tuple(m["run_id"] for m in longest.values()),
                                DB_PATH.stat().st_mtime_ns if DB_PATH.exists() else 0) if longest else {}
    out = [f"  Newest run uploaded: {max(map(when, runs)).isoformat()}. Anything later is not here yet."]
    for week, ms in by_week.items():
        label = f"  - Week of {week.isoformat()}{' (not over yet)' if week == monday else ''}: "
        if not ms:
            out.append(label + "no run recorded")
            continue
        long = longest[week]
        line = (f"{label}{sum(m['distance_m'] for m in ms) / 1000:.1f} km in {len(ms)} run(s), "
                f"longest {long['distance_m'] / 1000:.1f} km in {sec_to_hms_str(long['duration_sec'])}")
        c = cadence.get(long["run_id"])
        if c:
            line += (f" (cadence first third {c['first_spm']:.0f}, last third {c['last_spm']:.0f} spm, "
                     f"speed change {c['speed_change_pct']:+.0f}%)")
        out.append(line)

    out.append("- Each run (date: distance, time, average HR):")
    for m in sorted((m for ms in by_week.values() for m in ms), key=lambda m: pd.Timestamp(m["start_time_utc"])):
        hr = m.get("avg_hr")
        out.append(f"  - {when(m).isoformat()}: {m['distance_m'] / 1000:.1f} km, {sec_to_hms_str(m['duration_sec'])}"
                   + (f", {hr:.0f} bpm" if hr is not None and hr == hr and hr > 0 else ""))
    unread = [line for line in unread_strava_runs(history)
              if pd.to_datetime(line.split(" · ")[0], errors="coerce") >= pd.Timestamp(weeks[0])]
    if unread:
        out.append("- Runs Strava lists that could not be read, so they are missing above (time as Strava gives it):")
        out += [f"  - {line}" for line in unread]
    return out


def _coach_set(s: Any) -> str:
    """Every figure recorded for one set: weight, reps, distance, time, effort."""
    parts = []
    if s.weight_kg > 0:
        parts.append(f"{s.weight_kg:g} kg" + (f"×{s.reps:g}" if s.reps > 0 else ""))
    elif s.reps > 0:
        parts.append(f"{s.reps:g} reps")
    if s.distance_km > 0:
        parts.append(f"{s.distance_km * 1000:g} m")
    if s.duration_seconds > 0:
        parts.append(f"{s.duration_seconds:g} s")
    text = " ".join(parts) or "1 set (nothing recorded)"
    return text + (f" @RPE {s.rpe:g}" if s.rpe == s.rpe else "")


def coach_lifting(today: date) -> list[str]:
    """Workouts of this week and the 3 before it, sets per muscle, and best estimated 1RM against the 8 weeks before."""
    sets = load_dashboard_sets()
    if sets is None or sets.empty:
        return []
    # a column with no values comes out of the database as None rather than a blank number
    sets = sets.assign(**{c: pd.to_numeric(sets[c], errors="coerce")
                          for c in ("weight_kg", "reps", "distance_km", "duration_seconds", "rpe")})
    day = pd.to_datetime(sets["date"])
    monday = today - timedelta(days=today.weekday())
    start_day = pd.Timestamp(monday - timedelta(weeks=3))  # whole weeks, so none looks smaller than it was
    recent = sets[(day >= start_day) & (sets["set_type"] != "warmup")]
    out = [f"  Newest workout uploaded: {day.max():%Y-%m-%d}. Anything later is not here yet."]
    if recent.empty:
        return out + ["  - No workout recorded in the last 4 weeks."]
    for (start, title), workout in recent.sort_values("start_time", kind="stable").groupby(
            ["start_time", "title"], dropna=False):
        done = []
        for name, g in workout.groupby("exercise_title", sort=False):
            line = f"{name}: {', '.join(_coach_set(s) for s in g.itertuples())}"
            note = _one_line(g["exercise_notes"].iloc[0]) if "exercise_notes" in g else ""
            done.append(f"{line} (note: {note})" if note else line)
        note = _one_line(workout["description"].iloc[0]) if "description" in workout else ""
        out.append(f"  - {start:%Y-%m-%d} {_one_line(title)}{f' (note: {note})' if note else ''}: {'; '.join(done)}")

    out.append("- Sets per muscle per week (main muscle 1, helper muscle 0.5):")
    per_week = weekly_sets_per_muscle(recent)
    for i in range(3, -1, -1):
        week = (monday - timedelta(weeks=i)).isoformat()
        done_sets = ", ".join(f"{r.muscle} {r.sets:g}" for r in per_week[per_week["week_start"] == week].itertuples())
        out.append(f"  - Week of {week}{' (not over yet)' if i == 0 else ''}: {done_sets or 'no workout recorded'}")

    before = sets[(day >= start_day - pd.Timedelta(weeks=8)) & (day < start_day) & (sets["set_type"] != "warmup")]
    now_best = recent.assign(e=estimate_1rm(recent)).groupby("exercise_title")["e"].max().dropna()
    old_best = before.assign(e=estimate_1rm(before)).groupby("exercise_title")["e"].max()
    if not now_best.empty:
        out.append("- Best estimated 1RM, the 4 weeks above (the 8 weeks before them). I train at different gyms, "
                   "so machine weights may not be comparable:")
        for name, value in now_best.items():
            old = old_best.get(name, np.nan)
            was = (f"{old:.0f} kg" if old == old else
                   "no comparable set" if name in old_best.index else "not done")
            out.append(f"  - {name}: {value:.0f} kg ({was})")
    return out


def coach_plan(today: date) -> list[str]:
    """The race, and where this week sits in the plan."""
    cur = race_week_index(today)
    out = [f"  Race: {RACE_NAME} on {RACE_DATE.isoformat()} ({(RACE_DATE - today).days} days away), goal under 2:30 "
           "(7:00 /km). Singapore heat, so most runs are indoors on a treadmill."]
    if cur is None or today < PLAN_START:
        return out + [f"  Plan starts {PLAN_START.isoformat()}."]
    thr, easy, lng, km, tag = RACE_WEEKS[cur]
    out.append(f"  Plan week {cur + 1} of {len(RACE_WEEKS)}{f' ({tag})' if tag else ''}: threshold {thr}, "
               f"easy Z2 {easy}, long run {lng}.")
    return out


def coach_pointers(today: date) -> list[str]:
    """What the dashboard's own 'What to do next' rules say now, with the evidence they used."""
    history, saved = dashboard_runs()
    runs = combine_runs(history, saved)
    day = pd.Timestamp(today)
    out = next_steps(runs, load_dashboard_sets(), unread_strava_runs(history), day)
    out += plan_pointers(runs, day)
    out += recovery_pointers(runs, _coach_log("pain_log.json"), _coach_log("morning_log.json"), day)
    return [f"  - {line}" for line in out]


def coach_context(today: date) -> list[str]:
    """The prompt section covering training, recovery, rehab and experiments."""
    since = (today - timedelta(days=55)).isoformat()
    out = ["", "## 6. The rest of my training, recovery and rehab",
           f"Written on {today.isoformat()}. Logs cover the last 8 weeks. A missing entry means nothing was "
           "recorded, not that nothing happened."]
    for title, build in (("Race and training plan", lambda: coach_plan(today)),
                         ("What my dashboard's simple rules say now (rules of thumb, not advice)",
                          lambda: coach_pointers(today)),
                         ("Running, last 8 weeks", lambda: coach_running(today)),
                         ("Strength training, this week and the 3 before (working sets)", lambda: coach_lifting(today)),
                         ("After-run pain log", lambda: coach_pain(since)),
                         ("Morning check", lambda: coach_morning(since)),
                         ("Rehab exercises", lambda: coach_rehab(since)),
                         ("My experiments", lambda: coach_experiments(today))):
        try:
            lines = build() or ["  - Nothing recorded."]
        except Exception:  # one unreadable source must not stop the prompt
            lines = ["  - Could not be read, so treat this as unknown."]
        out += ["", f"### {title}", *lines]
    return out


# ---------------------------------------------------------------------------
# Tab: Coach
# ---------------------------------------------------------------------------
def render_coach(ctx: dict) -> None:
    store, meta, settings, slug = ctx["store"], ctx["meta"], ctx["settings"], ctx["slug"]
    st.caption("Packages this workout with your running, lifting, pain, morning, rehab and experiment records into one "
               "prompt to paste into Claude, ChatGPT or Gemini. It includes health details, so check it before pasting. "
               "Tap Generate again after logging something new.")
    if not meta:
        empty_state("No runs yet", "Upload a workout first.")
        return
    opts = {run_label(m): m for m in reversed(meta)}
    m = opts[st.selectbox("Workout", list(opts.keys()), key=f"ai_pick_{slug}")]
    rs = store.load_run(m["run_id"])

    c1, c2 = st.columns(2)
    with c1:
        intent = st.selectbox("Goal", ["Zone 2 aerobic base", "Tempo / steady state", "Threshold intervals (e.g. 5×1 km)",
                                       "2.4 km time trial / race", "Long run", "Recovery / easy + strides", "Calibration step test"],
                              key=f"ai_intent_{slug}")
        rpe = st.slider("RPE (1–10)", 1, 10, 6, key=f"ai_rpe_{slug}")
    with c2:
        env_choice = st.selectbox("Environment", ["Auto", "Outdoor", "Indoor"], key=f"ai_env_{slug}")
        block = st.selectbox("Telemetry detail", [60, 30, 10, 120], key=f"ai_blk_{slug}",
                             format_func=lambda s: {60: "60 s blocks (balanced)", 30: "30 s (intervals)",
                                                    10: "10 s (fine detail, short reps)", 120: "120 s (long runs)"}[s])
    override = 0.0
    if m.get("is_indoor") or env_choice == "Indoor":
        override = st.number_input("Constant treadmill speed (km/h, 0 = use watch)", 0.0, 22.0, 0.0, 0.1, key=f"ai_tm_{slug}",
                                   help="Use on steady treadmill runs when the wrist speed drifted from the belt speed.")
    notes = st.text_input("Context (sleep, soreness, shoes, incline…)", placeholder="e.g. 5 h sleep, heavy legs from gym", key=f"ai_notes_{slug}")

    sk = f"ai_bundle_{slug}"
    if st.button("✨ Generate prompt", type="primary", key=f"ai_gen_{slug}", **full_width(st.button)):
        with st.spinner("Crunching telemetry…"):
            st.session_state[sk] = (*build_ai_analysis_bundle(
                ctx["profile"], rs, m, meta, settings, ctx["zones"], ctx["cal_points"], ctx["clean_all"],
                env_choice, intent, rpe, notes, int(block), float(override),
                coach_context(date.fromisoformat(local_date_str(pd.Timestamp.now(tz="UTC"))))), m["run_id"])
    if sk not in st.session_state:
        return
    text, s, chart_df, rid = st.session_state[sk]
    if rid != m["run_id"]:
        st.info("This prompt is for a different run. Tap **Generate prompt** to refresh it.")
    a, b, c, d = st.columns(4)
    a.metric("vs baseline", f"{s['settled_delta']:+.1f} bpm" if np.isfinite(s["settled_delta"]) else "—")
    b.metric("Decoupling", f"{s['drift_pct']:+.1f}%" if np.isfinite(s["drift_pct"]) else "—")
    c.metric("Main zone", s["primary_zone"])
    d.metric("Size", f"~{len(text) // 4:,} tok")
    if not chart_df.empty:
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=chart_df["time_min"], y=chart_df["actual_hr"], mode="lines", name="Actual HR",
                                 line=dict(color=COLORS["hr"], width=2.4), customdata=chart_df["pace_str"],
                                 hovertemplate="%{x:.0f} min · %{customdata}/km<br><b>%{y:.0f} bpm</b><extra></extra>"))
        fig.add_trace(go.Scatter(x=chart_df["time_min"], y=chart_df["expected_hr"], mode="lines", name=f"Expected ({s['run_env']})",
                                 line=dict(color=COLORS["cal"], width=2, dash="dash"), hovertemplate="exp %{y:.0f}<extra></extra>"))
        fig.update_xaxes(title="Elapsed (min)")
        show_chart(style_fig(fig, 230), key=f"ai_chart_{slug}")
    st.caption("Tap the copy icon (top-right of the box), then paste into your AI chat.")
    st.code(text, language="markdown")
    st.download_button("⬇️ Download .md", data=text.encode("utf-8"), file_name=f"coach_{slug}_{m['run_date']}.md",
                       mime="text/markdown", key=f"ai_dl_{slug}", **full_width(st.download_button))


# ---------------------------------------------------------------------------
# Tab: Data & Settings
# ---------------------------------------------------------------------------
def render_data(ctx: dict) -> None:
    store, meta, settings, clean_all, slug, eng = ctx["store"], ctx["meta"], ctx["settings"], ctx["clean_all"], ctx["slug"], ctx["engineer"]

    section(f"{ctx['profile']}'s settings")
    observed_max = max((m.get("max_hr") or 0) for m in meta) if meta else 0
    with st.form(f"settings_form_{slug}", border=True):
        c1, c2 = st.columns(2)
        with c1:
            hr_max = st.number_input("Max HR", 140, 230, int(settings["hr_max"]), 1,
                                     help=f"Highest HR seen in your uploads: {observed_max} bpm" if observed_max else None)
            hl_opts = [7, 14, 21, 42, 90]
            half_life = st.selectbox("Fitness memory", hl_opts, index=hl_opts.index(settings["half_life_days"]) if settings["half_life_days"] in hl_opts else 2,
                                     format_func=lambda d: f"{d} days half-life", help="How quickly older runs fade from 'current fitness'.")
        with c2:
            hr_rest = st.number_input("Resting HR", 30, 100, int(settings["hr_rest"]), 1)
            heat = st.slider("Fallback heat offset (+bpm)", 0.0, 25.0, float(settings["manual_heat_offset_bpm"]), 1.0,
                             help="Used only when your calibration lacks indoor or outdoor stages.")
        adv = dict(settings)
        if eng:
            st.markdown("**Signal processing & regression**")
            e1, e2 = st.columns(2)
            with e1:
                cm = st.number_input("GPS cutoff (min)", 4, 12, int(settings["cutoff_pace_sec"] // 60), 1)
                adv["hr_lag_sec"] = st.slider("Cardiac lag (s)", 0, 60, int(settings["hr_lag_sec"]), 5)
                adv["model_order"] = st.selectbox("Curve family", [1, 2, 3, 4], index=[1, 2, 3, 4].index(int(settings["model_order"])),
                                                  format_func=lambda o: MODEL_LABELS[o])
                adv["min_cadence_spm"] = st.number_input("Min cadence (spm)", 0, 170, int(settings["min_cadence_spm"]), 5)
            with e2:
                cs = st.number_input("GPS cutoff (sec)", 0, 55, int(settings["cutoff_pace_sec"] % 60), 5)
                adv["bin_sec"] = st.selectbox("Steady-state bins", [1, 10, 15, 30], index=[1, 10, 15, 30].index(int(settings["bin_sec"])) if int(settings["bin_sec"]) in (1, 10, 15, 30) else 2,
                                              format_func=lambda s: "Raw points" if s == 1 else f"{s} s median")
                adv["weight_settled"] = st.checkbox("Down-weight warm-up ramp", bool(settings["weight_settled"]))
                adv["filter_dropouts"] = st.checkbox("Reject GPS speed dropouts", bool(settings["filter_dropouts"]))
                adv["exclude_hills"] = st.checkbox("Exclude hills (>5% grade)", bool(settings["exclude_hills"]))
            adv["cutoff_pace_sec"] = int(cm * 60 + cs)
        if st.form_submit_button("Save settings", type="primary", **full_width(st.form_submit_button)):
            new = {**adv, "hr_max": int(hr_max), "hr_rest": int(hr_rest), "half_life_days": int(half_life),
                   "manual_heat_offset_bpm": float(heat)}
            if new["hr_rest"] >= new["hr_max"] - 40:
                st.error("Resting HR must be at least 40 bpm below max HR.")
            else:
                st.session_state["flash"] = store.save_settings(new)
                st.rerun()

    st.divider()
    if not meta:
        empty_state("No runs stored", "Upload runs with Add runs at the top.")
    else:
        section(f"Stored runs ({len(meta)})")
        counts = clean_all.groupby("run_id").size().to_dict() if not clean_all.empty else {}
        rows = []
        for m in reversed(meta):
            kept = counts.get(m["run_id"], 0) * max(int(settings["bin_sec"]), 1)
            q = min(100.0, kept / max(m["duration_sec"], 1.0) * 100)
            wx = m.get("weather") or {}
            rows.append({"Delete": False, "Date": m["run_date"], "Env": env_icon(m),
                         "km": round(m["distance_m"] / 1000, 2), "Time": sec_to_hms_str(m["duration_sec"]),
                         "HR avg/max": f"{m.get('avg_hr') or '—'} / {m.get('max_hr') or '—'}",
                         "Dew °C": wx.get("dew_c"), "Usable": q, "File": m["file_name"], "_id": m["run_id"]})
        tbl = pd.DataFrame(rows)
        edited = st.data_editor(
            tbl.drop(columns=["_id"]), hide_index=True, key=f"runs_tbl_{slug}_{store.version()}", **full_width(st.data_editor),
            disabled=["Date", "Env", "km", "Time", "HR avg/max", "Dew °C", "Usable", "File"],
            column_config={
                "Delete": st.column_config.CheckboxColumn("🗑️", width="small"),
                "Usable": st.column_config.ProgressColumn("Usable", min_value=0, max_value=100, format="%.0f%%",
                                                          help="Share of the run that passed the steady-state filters"),
                "Dew °C": st.column_config.NumberColumn(format="%.1f"),
            })
        sel = set(tbl.loc[edited["Delete"].fillna(False).to_numpy(bool), "_id"])
        d1, d2 = st.columns(2)
        with d1:
            with st.popover(f"🗑️ Delete {len(sel)} run(s)" if sel else "🗑️ Delete selected", disabled=not sel, **full_width(st.popover)):
                st.write(f"Permanently delete {len(sel)} run(s) for {ctx['profile']}? This also removes them from GitHub.")
                if st.button("Delete permanently", type="primary", key=f"del_go_{slug}"):
                    st.session_state["flash"] = f"Deleted {len(sel)} run(s): {store.delete_runs(sel)}"
                    st.rerun()
        with d2:
            missing = [m for m in meta if not m.get("is_indoor") and not m.get("weather") and m.get("start_lat") is not None]
            if st.button(f"Fill missing weather ({len(missing)})", disabled=not missing, key=f"wx_fill_{slug}", **full_width(st.button)):
                updates = {}
                prog = st.progress(0.0)
                for i, m in enumerate(missing[:40]):
                    wx = fetch_run_weather(m["start_lat"], m["start_lon"], m["start_time_utc"], m["duration_sec"])
                    if wx:
                        updates[m["run_id"]] = {"weather": wx}
                    prog.progress((i + 1) / min(len(missing), 40))
                if updates:
                    sync_msg = store.update_meta(updates, f"Weather ({ctx['profile']})")
                    st.session_state["flash"] = f"Weather added to {len(updates)} run(s): {sync_msg}"
                else:
                    st.session_state["flash"] = "Weather service unreachable. Try again later."
                st.rerun()

    st.divider()
    section("Sync & backup")
    s1, s2 = st.columns(2)
    with s1:
        if st.button("⟳ Re-pull from GitHub", disabled=not store.gh.enabled, key=f"pull_{slug}", **full_width(st.button),
                     help="Replace this device's copy with the GitHub copy"):
            _hydrate_once.clear()
            st.session_state["flash"] = store.force_pull()
            st.rerun()
    with s2:
        if meta:
            buf = io.BytesIO()
            frames = [store.load_run(m["run_id"]) for m in meta]
            pd.concat(frames, ignore_index=True).to_parquet(buf, index=False)
            st.download_button("💾 Backup (parquet + JSON)", data=_zip_backup(store, buf.getvalue()),
                               file_name=f"{slug}_hr_pace_backup.zip", mime="application/zip", key=f"bk_{slug}", **full_width(st.download_button))
    if eng and not clean_all.empty:
        st.download_button("⬇️ Clean bins (CSV)", data=clean_all.to_csv(index=False).encode(), file_name=f"{slug}_clean_bins.csv",
                           mime="text/csv", key=f"csv_{slug}", **full_width(st.download_button))
    if not store.gh.enabled:
        st.caption("GitHub sync is off. Data lives on this server only and can be lost when the app restarts. "
                   "Add `GITHUB_TOKEN`, `GITHUB_REPO` and `GITHUB_BRANCH = \"data\"` to your Streamlit secrets.")


def _zip_backup(store: ProfileStore, trackpoints: bytes) -> bytes:
    import zipfile
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("trackpoints.parquet", trackpoints)
        for p in (store.meta_path, store.settings_path, store.cal_path):
            if p.exists():
                z.writestr(p.name, p.read_bytes())
    return out.getvalue()


# ---------------------------------------------------------------------------
# Upload flow
# ---------------------------------------------------------------------------
def render_uploader(store: ProfileStore, meta: list[dict], profile: str) -> None:
    nonce_key = f"upl_nonce_{store.slug}"
    st.session_state.setdefault(nonce_key, 0)
    files = st.file_uploader(f"Runs for **{profile}**: .fit, .tcx, .gpx (multiple OK)", type=None,  # iOS greys out .fit/.tcx when extensions are restricted
                             accept_multiple_files=True, key=f"uploader_{store.slug}_{st.session_state[nonce_key]}")
    fetch_wx = st.checkbox("Fetch weather for outdoor runs", value=True, key=f"upl_wx_{store.slug}")
    if not files:
        return
    existing = list(meta)
    items, dups, errors, non_running = [], [], [], []
    with st.status(f"Processing {len(files)} file(s)…", expanded=False) as status:
        for uf in files:
            if not uf.name.lower().removesuffix(".gz").endswith((".fit", ".tcx", ".gpx")):
                errors.append(f"**{uf.name}**: not a .fit, .tcx or .gpx file")
                continue
            try:
                df, m = parse_workout_bytes(uf.getvalue(), uf.name)
            except Exception as exc:
                errors.append(f"**{uf.name}**: {exc}")
                continue
            dup = find_duplicate(m, existing)
            if dup:
                dups.append(f"{uf.name} (same as {dup['file_name']})")
                continue
            if m["sport"] not in ("running", "run", "trail_running", "treadmill_running", "walking", "generic", ""):
                non_running.append(f"{uf.name} ({m['sport']})")
            if fetch_wx and not m["is_indoor"] and m["start_lat"] is not None:
                status.update(label=f"Fetching weather for {uf.name}…")
                m["weather"] = fetch_run_weather(m["start_lat"], m["start_lon"], m["start_time_utc"], m["duration_sec"])
            items.append((df, m))
            existing.append(m)
        if items:
            status.update(label="Saving…")
            msg = store.add_runs(items)
            status.update(label=f"Added {len(items)} run(s): {msg}", state="complete")
        else:
            status.update(label="Nothing new to add", state="complete" if not errors else "error")
    if items:
        st.session_state["flash"] = f"Added {len(items)} run(s) to {profile}."
    if dups:
        st.session_state["flash_info"] = "Skipped duplicates: " + ", ".join(dups)
    if non_running:
        st.session_state["flash_warn"] = "Not tagged as running (check these are runs): " + ", ".join(non_running)
    if errors:
        st.session_state["flash_err"] = errors
    st.session_state[nonce_key] += 1  # clears the uploader
    st.rerun()


# ---------------------------------------------------------------------------
# Dashboard (open with ?view=dashboard)
# ---------------------------------------------------------------------------
def lift_sessions(sets: pd.DataFrame, exercise: str) -> pd.DataFrame:
    """One row per workout for one exercise, oldest first. Warm-ups are left out."""
    d = sets[(sets["exercise_title"] == exercise) & (sets["set_type"] != "warmup")]
    d = d.assign(est_1rm=estimate_1rm(d))
    return d.groupby("start_time", as_index=False).agg(
        sets=("set_index", "size"), top_weight=("weight_kg", "max"),
        top_reps=("reps", "max"), est_1rm=("est_1rm", "max"))


def muscle_strength_index(sets: pd.DataFrame, muscle: str) -> pd.DataFrame:
    """Monthly strength score for one muscle group: 100 = your usual level.

    Each workout's best estimated 1RM is compared with the median for that same exercise, so
    heavy and light exercises can be combined. A month's score is the middle of those figures.
    Main-muscle exercises done in at least 3 workouts count.
    """
    scores = []
    for name in MUSCLE_EXERCISES.get(muscle, ()):
        done = lift_sessions(sets, name).dropna(subset=["est_1rm"])
        if len(done) >= 3:
            scores.append(pd.DataFrame({"month": done["start_time"].astype("datetime64[ns]").dt.strftime("%Y-%m"),
                                        "score": done["est_1rm"] / done["est_1rm"].median() * 100,
                                        "exercise": name}))
    if not scores:
        return pd.DataFrame(columns=["month", "score", "exercises"])
    return pd.concat(scores).groupby("month", as_index=False).agg(
        score=("score", "median"), exercises=("exercise", "nunique"))


def render_muscle_progress(sets: pd.DataFrame, muscle: str) -> None:
    weekly = weekly_sets_per_muscle(sets)
    weekly = weekly[weekly["muscle"] == muscle]
    if not weekly.empty:
        day = pd.to_datetime(sets["date"]).max()
        last_week = day - pd.Timedelta(days=day.weekday())
        weeks = pd.date_range(weekly["week_start"].min(), last_week, freq="7D")
        values = weekly.set_index(pd.to_datetime(weekly["week_start"]))["sets"].reindex(weeks, fill_value=0)
        section(f"{muscle}: sets per week")
        fig = go.Figure(go.Bar(x=values.index, y=values.values, marker_color=COLORS["pace"],
                               hovertemplate="Week of %{x|%d %b}<br>%{y} sets<extra></extra>"))
        show_chart(style_fig(fig, height=240, legend=False), key="muscle_sets")
        st.caption("Helper sets count as half. The latest week may be unfinished.")

    index = muscle_strength_index(sets, muscle)
    section(f"{muscle}: strength trend")
    if index.empty:
        st.caption("Not enough data yet: needs an exercise with an estimated 1RM in 3 or more workouts.")
        return
    fig = go.Figure(go.Scatter(x=pd.to_datetime(index["month"]), y=index["score"], mode="lines+markers",
                               customdata=index["exercises"], line=dict(color=COLORS["hr"], width=2),
                               hovertemplate="%{x|%b %Y}<br>%{y:.0f} · %{customdata} exercises<extra></extra>"))
    fig.add_hline(y=100, line_dash="dot", line_color=COLORS["muted"])
    fig.update_xaxes(tickformat="%b %Y")
    show_chart(style_fig(fig, height=240, legend=False), key="muscle_strength")
    st.caption("100 is your usual level for each exercise. Different gym machines add noise, "
               "so look at the direction over several months. The latest month may be unfinished.")


def render_lifts(sets: pd.DataFrame | None) -> None:
    if sets is None:
        empty_state("No lifting data", "Upload your Hevy export under Add new data.")
        return

    counts = sets.groupby("exercise_title")["start_time"].nunique().sort_values(ascending=False, kind="stable")
    c1, c2, c3 = st.columns(3)
    c1.metric("Workouts", sets["start_time"].nunique())
    c2.metric("Exercises", len(counts))
    c3.metric("Last workout", sets["start_time"].max().strftime("%d %b"))

    muscle = st.selectbox("Muscle group", ["All muscles", *MUSCLE_EXERCISES])
    names = list(counts.index)
    if muscle != "All muscles":
        render_muscle_progress(sets, muscle)
        names = [n for n in names if n in MUSCLE_EXERCISES[muscle]]
        if not names:
            return
        section("One exercise")

    name = st.selectbox("Exercise", names, format_func=lambda n: f"{n} · {counts[n]} workouts")
    main_muscle = next((m for m, names in MUSCLE_EXERCISES.items() if name in names), None)
    helpers = [m for muscles, names in HELPER_MUSCLES if name in names for m in muscles]
    if main_muscle:
        st.caption(f"Main muscle: {main_muscle}" + (f" · helpers: {', '.join(helpers)}" if helpers else ""))

    done = lift_sessions(sets, name)
    if done.empty:
        empty_state("Warm-ups only", "There are no working sets for this exercise.")
        return

    # Best figure to chart: estimated 1RM, else weight, else reps (bodyweight and timed moves).
    for col, title, unit in (("est_1rm", "Estimated 1RM", "kg"), ("top_weight", "Top weight", "kg"),
                             ("top_reps", "Most reps in a set", "reps")):
        values = done[["start_time", col]].dropna()
        if not values.empty:
            break
    if values.empty:
        st.caption("No weight or reps recorded for this exercise.")
    else:
        m1, m2 = st.columns(2)
        m1.metric(f"Latest ({values['start_time'].iloc[-1]:%d %b})", f"{values[col].iloc[-1]:.1f} {unit}")
        m2.metric("Best ever", f"{values[col].max():.1f} {unit}")
        section(title)
        fig = go.Figure(go.Scatter(x=values["start_time"], y=values[col], mode="lines+markers",
                                   line=dict(color=COLORS["pace"], width=2), marker=dict(size=7),
                                   hovertemplate="%{x|%d %b %Y}<br>%{y:.1f} " + unit + "<extra></extra>"))
        show_chart(style_fig(fig, height=300, legend=False), key="lift_chart")
        if col == "est_1rm":
            st.caption("Epley estimate from sets of 12 reps or fewer. Body weight is not included. "
                       "Estimates are good to roughly 5–10% for sets of 10 or fewer reps and rougher above that, "
                       "so watch the trend, not single points.")

    section("Last 5 workouts")
    recent = sets[(sets["exercise_title"] == name) & sets["start_time"].isin(done["start_time"].tail(5))]
    recent = recent.sort_values(["start_time", "set_index"], ascending=[False, True])
    st.dataframe(pd.DataFrame({
        "Date": recent["start_time"].dt.strftime("%d %b %Y"), "Set": recent["set_type"],
        "kg": recent["weight_kg"], "Reps": recent["reps"],
    }), hide_index=True, **full_width(st.dataframe))


def combine_runs(history: list[dict], saved: list[dict]) -> list[dict]:
    """Full history plus any run saved in the app that the history lacks. Oldest first."""
    out = list(history)
    out += [m for m in saved if not find_duplicate(m, history)]
    return sorted(out, key=lambda m: pd.Timestamp(m["start_time_utc"]))


def _query_db(sql: str, params: tuple = ()) -> pd.DataFrame:
    """Read from the database without being able to change it."""
    db = sqlite3.connect(DB_PATH.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        return pd.read_sql(sql, db, params=params)
    finally:
        db.close()


def dashboard_runs() -> tuple[list[dict], list[dict]]:
    """(history from my-data.db, runs saved in the app). Either can be empty."""
    table = _db_table("runs")
    history = [] if table is None else table.to_dict("records")
    return history, ProfileStore(OWNER).load_meta()


def dashboard_run_points(run_id: str) -> pd.DataFrame:
    store = ProfileStore(OWNER)
    if store.run_path(run_id).exists():
        return store.load_run(run_id)
    df = _query_db("SELECT * FROM trackpoints WHERE run_id = ?", (run_id,))
    df["time"] = pd.to_datetime(df["time"], utc=True, format="ISO8601")
    for col in ("hr", "speed_ms", "cadence_spm"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def _pace(m: dict) -> str:
    return sec_to_pace_str(m["duration_sec"] / (m["distance_m"] / 1000)) if m["distance_m"] > 0 else "—"


def _has_hr(m: dict) -> bool:
    return pd.notna(m.get("avg_hr")) and m["avg_hr"] > 0


def render_runs(runs: list[dict]) -> None:
    if not runs:
        empty_state("No runs", "Upload runs in the app first.")
        return
    c1, c2, c3 = st.columns(3)
    c1.metric("Runs", len(runs))
    c2.metric("Total", f"{sum(m['distance_m'] for m in runs) / 1000:.0f} km")
    c3.metric("Longest", f"{max(m['distance_m'] for m in runs) / 1000:.1f} km")

    newest = list(reversed(runs))
    i = st.selectbox("Run", range(len(newest)), format_func=lambda i:
                     f"{local_date_str(newest[i]['start_time_utc'])} · {newest[i]['distance_m'] / 1000:.1f} km")
    m = newest[i]
    a, b, c = st.columns(3)
    a.metric("Time", sec_to_hms_str(m["duration_sec"]))
    b.metric("Pace /km", _pace(m))
    c.metric("Avg HR", f"{m['avg_hr']:.0f}" if _has_hr(m) else "—")
    points = dashboard_run_points(m["run_id"])
    drift, fade = heart_rate_drift(points), cadence_fade(points)
    d, e = st.columns(2)
    d.metric("Heart-rate drift", "—" if drift is None else f"{drift:.1f}%")
    e.metric("Cadence fade", "—" if fade is None else f"{fade['fade_spm']:.0f} spm")
    st.caption("A dash means there was not enough steady running to measure. Both need 15 minutes after warm-up.")
    if drift is not None:
        st.caption(drift_reading(drift, running_speed_cv(points)))

    section("Latest 20 runs")
    st.dataframe(pd.DataFrame([{
        "Date": local_date_str(r["start_time_utc"]), "km": round(r["distance_m"] / 1000, 2),
        "Pace": _pace(r), "Avg HR": round(r["avg_hr"]) if _has_hr(r) else None,
    } for r in newest[:20]]), hide_index=True, **full_width(st.dataframe))


def _bar(x, y, unit: str, color: str, key: str) -> None:
    fig = go.Figure(go.Bar(x=pd.to_datetime(x), y=y, marker_color=color,
                           hovertemplate="Week of %{x|%d %b %Y}<br>%{y:.1f} " + unit + "<extra></extra>"))
    show_chart(style_fig(fig, height=220, legend=False), key=key)


def _db_table(table: str) -> pd.DataFrame | None:
    """A whole table from the database, or None if it is not there yet."""
    if not DB_PATH.exists():
        return None
    if _query_db("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)).empty:
        return None
    return _query_db(f"SELECT * FROM {table}")


def _update_db(change) -> None:
    """Apply `change` to a copy of the database, then swap it in, so a failure changes nothing."""
    tmp = DB_PATH.with_suffix(".new.db")
    tmp.unlink(missing_ok=True)
    if DB_PATH.exists():
        shutil.copyfile(DB_PATH, tmp)
    db = sqlite3.connect(tmp)
    try:
        change(db)
        db.commit()
    except Exception:
        db.close()
        tmp.unlink(missing_ok=True)
        raise
    db.close()
    tmp.replace(DB_PATH)


def import_hevy(raw_bytes: bytes) -> str:
    """Add a Hevy export. A workout already stored is replaced, never added again."""
    new = parse_hevy_csv(raw_bytes)
    old = _db_table("lifting_sets")
    added = new["start_time"].nunique()
    combined = new
    if old is not None:
        old["start_time"] = pd.to_datetime(old["start_time"], format="ISO8601")
        added = len(set(new["start_time"]) - set(old["start_time"]))
        combined = pd.concat([old[~old["start_time"].isin(new["start_time"])], new], ignore_index=True)
    combined = combined.sort_values("start_time", kind="stable")
    _update_db(lambda db: combined.to_sql("lifting_sets", db, index=False, if_exists="replace"))
    return f"Hevy: {added} new workout(s)."


def import_strava_zip(zip_file) -> str:
    """Add the runs from a Strava export (.zip). Runs already stored are skipped."""
    try:
        archive = zipfile.ZipFile(zip_file)
        names = archive.namelist()
    except zipfile.BadZipFile as exc:
        raise ValueError("not a readable .zip file") from exc
    if "activities.csv" not in names:
        raise ValueError("this is not a Strava export (no activities.csv inside)")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "activities").mkdir()
        (root / "activities.csv").write_bytes(archive.read("activities.csv"))
        total = 0
        for info in archive.infolist():
            parts = info.filename.split("/")
            if len(parts) != 2 or parts[0] != "activities" or parts[1] in ("", ".", "..") or "\\" in parts[1]:
                continue  # only activity files; photos, messages and the rest are never unpacked
            total += info.file_size
            if info.file_size > MAX_UPLOAD_MB * 1024 * 1024 or total > 1024 ** 3:
                raise ValueError("the export unpacks to more than this app can handle")
            (root / "activities" / parts[1]).write_bytes(archive.read(info))
        runs, notes = read_strava_export(root)
        listed = pd.read_csv(root / "activities.csv", encoding="utf-8-sig")
    listed = listed[["Activity Date", "Activity Type", "Distance", "Filename"]]

    stored = _db_table("runs")
    known = [] if stored is None else stored.to_dict("records")
    new = [(df, m) for df, m in runs if not find_duplicate(m, known)]

    def change(db):
        listed.to_sql("strava_listed", db, index=False, if_exists="replace")
        if not new:
            return
        summaries = pd.DataFrame([{k: json.dumps(v) if isinstance(v, (dict, list)) else v
                                   for k, v in m.items()} for _, m in new])
        points = pd.concat([df.assign(run_id=m["run_id"]) for df, m in new], ignore_index=True)
        for table, frame in (("runs", summaries), ("trackpoints", points)):
            columns = [r[1] for r in db.execute(f"PRAGMA table_info({table})")]
            if columns:
                frame = frame.reindex(columns=columns)
            frame.to_sql(table, db, index=False, if_exists="append")

    _update_db(change)
    return (f"Strava: {len(new)} new run(s), {len(runs) - len(new)} already stored, "
            f"{len(notes['failed'])} unreadable.")


def backup_history() -> tuple[str, str] | None:
    """Copy the dashboard's history to GitHub, so a restarted server doesn't lose an import."""
    gh = GitHubSync()
    if not gh.enabled:
        return None
    if not HISTORY_MARK.exists():  # uploading now could overwrite a newer copy that wasn't read
        return ("error", "Not copied to GitHub because GitHub's copy couldn't be read. Reload, then upload again.")
    ok, message = gh.commit({HISTORY_COPY: gzip.compress(DB_PATH.read_bytes(), 6)}, "History update")
    if ok:
        return ("ok", "History copied to GitHub.")
    return ("error", f"Not copied to GitHub ({message}), so this import is lost if the app restarts.")


def render_import() -> None:
    nonce = st.session_state.setdefault("import_nonce", 0)
    with st.expander("Add new data"):
        st.caption("Upload your Hevy export (.csv) or your Strava export (.zip, as downloaded). "
                   "Anything already stored is skipped.")
        files = st.file_uploader("Hevy or Strava export", type=None, accept_multiple_files=True,
                                 key=f"import_{nonce}")
    for kind, message in st.session_state.pop("import_results", []):
        (st.success if kind == "ok" else st.error)(message)
    if not files:
        return
    results = []
    with st.spinner("Reading your files. A Strava export can take a minute."):
        for f in files:
            try:
                if f.name.lower().endswith(".csv"):
                    results.append(("ok", import_hevy(f.getvalue())))
                elif f.name.lower().endswith(".zip"):
                    results.append(("ok", import_strava_zip(f)))
                else:
                    results.append(("error", f"{f.name}: not a .csv or .zip file"))
            except Exception as exc:
                results.append(("error", f"{f.name}: {exc}"))
    if any(kind == "ok" for kind, _ in results):
        with st.spinner("Copying your history to GitHub…"):
            saved = backup_history()
        if saved:
            results.append(saved)
    st.session_state["import_results"] = results
    st.session_state["import_nonce"] += 1  # clears the uploader
    st.rerun()


def next_steps(runs: list[dict], sets: pd.DataFrame | None, unread: list[str], today: pd.Timestamp) -> list[str]:
    """Plain-English pointers: the last 7 days compared with the 4 weeks before them."""
    start = today - pd.Timedelta(days=6)
    base = start - pd.Timedelta(days=28)
    out = []

    run_days = [(pd.Timestamp(local_date_str(m["start_time_utc"])), m["distance_m"] / 1000)
                for m in runs if m.get("sport") != "walking"]
    lift_days = None if sets is None else pd.to_datetime(sets["date"])
    latest = [d for d, _ in run_days] + ([] if lift_days is None else [lift_days.max()])
    if latest and max(latest) < start:
        out.append(f"Your newest data is from {max(latest):%d %b}. Upload newer exports first.")

    if not run_days or min(d for d, _ in run_days) > base:
        out.append("Running: not enough data yet (needs about 5 weeks).")
    else:
        recent = [km for d, km in run_days if start <= d <= today]
        before = [km for d, km in run_days if base <= d < start]
        if not recent:
            out.append(f"Running: no run in the last 7 days. The last was {max(d for d, _ in run_days):%d %b}.")
        elif not before:
            out.append("Running: first runs after 4 weeks or more off. Build up gently.")
        else:
            long, best = max(recent), max(before)
            change = (long / best - 1) * 100
            if change > 10:
                out.append(f"Long run: {long:.1f} km, {change:.0f}% longer than your best of the 4 weeks before. "
                           "Keep the next one about the same.")
            elif change < -10:
                out.append(f"Long run: {long:.1f} km, shorter than your recent best of {best:.1f} km. "
                           f"There is room to build back towards it.")
            else:
                out.append(f"Long run: {long:.1f} km, in line with your recent best of {best:.1f} km.")
            usual = sum(before) / 4
            if sum(recent) > usual * 1.3:
                out.append(f"Distance: {sum(recent):.1f} km in 7 days against a usual {usual:.1f} km. "
                           "That is a big step up, so consider an easier week next.")
        missing = pd.to_datetime([u.split(" · ")[0] for u in unread], format="%b %d, %Y, %I:%M:%S %p",
                                 errors="coerce")
        count = int(((missing >= base) & (missing < today + pd.Timedelta(days=1))).sum())
        if count:
            out.append(f"{count} Strava run(s) from this period could not be read, so running figures may be low.")

    if lift_days is None or lift_days.min() > base:
        out.append("Lifting: not enough data yet (needs about 5 weeks).")
        return out
    this_week = sets[(lift_days >= start) & (lift_days <= today)]
    before_sets = sets[(lift_days >= base) & (lift_days < start)]
    if this_week.empty:
        out.append("Lifting: no workout in the last 7 days.")
        return out
    now = weekly_sets_per_muscle(this_week).groupby("muscle")["sets"].sum()
    usual_sets = weekly_sets_per_muscle(before_sets).groupby("muscle")["sets"].sum() / 4
    low = [f"{m} ({now.get(m, 0):g} sets, usually {u:.0f})" for m, u in usual_sets.items()
           if m != "Unmapped" and u >= 2 and now.get(m, 0) < u / 2]
    out.append("Muscles low in the last 7 days: " + ", ".join(low) + "." if low
               else "Lifting: no muscle is far below its usual sets.")
    return out


def _week_start(day: str) -> str:
    d = date.fromisoformat(day)
    return (d - timedelta(days=d.weekday())).isoformat()


def recovery_pointers(runs: list[dict], pain: list[dict], morning: list[dict], today: pd.Timestamp) -> list[str]:
    """Pointers from the pain and morning logs, each with the evidence and a plain "not enough data yet"."""
    now, start = f"{today:%Y-%m-%d}", f"{today - pd.Timedelta(days=6):%Y-%m-%d}"
    out = []
    recent = [e for e in pain if start <= e["date"] <= now]
    if not pain:
        out.append("Pain: nothing logged yet, so pain cannot be compared with your distance.")
    elif not recent:
        out.append("Pain: no pain entry in the last 7 days.")
    else:
        worst = max(e["pain"] for e in recent)
        stays = [e for e in recent if e.get("gone_next_morning") is False]
        if stays:
            out.append(f"Pain: {len(stays)} entr{'y' if len(stays) == 1 else 'ies'} in the last 7 days still there "
                       "next morning. Your plan says not to increase that week and to tell your physio.")
        elif worst >= 4:
            out.append(f"Pain: up to {worst}/10 in the last 7 days. Keep the next run easy and watch it.")
        else:
            out.append(f"Pain: at most {worst}/10 in the last 7 days.")

    km: dict[str, float] = {}
    for m in runs:
        if m.get("sport") != "walking":
            wk = _week_start(local_date_str(m["start_time_utc"]))
            km[wk] = km.get(wk, 0.0) + m["distance_m"] / 1000
    by_week: dict[str, list[int]] = {}
    for e in pain:
        by_week.setdefault(_week_start(e["date"]), []).append(e["pain"])
    weeks = [w for w in by_week if w in km]
    if len(weeks) < 6:
        out.append(f"Pain and distance: not enough data yet ({len(weeks)} of 6 weeks with a pain entry and a run).")
    else:
        mid = float(np.median([km[w] for w in weeks]))
        hi = [np.mean(by_week[w]) for w in weeks if km[w] > mid]
        lo = [np.mean(by_week[w]) for w in weeks if km[w] <= mid]
        if hi and lo:
            gap = float(np.mean(hi) - np.mean(lo))
            if abs(gap) < 1:
                out.append(f"Pain and distance: over {len(weeks)} weeks, pain is similar in longer weeks "
                           f"({np.mean(hi):.1f}/10) and shorter weeks ({np.mean(lo):.1f}/10).")
            else:
                word = "higher" if gap > 0 else "lower"
                out.append(f"Pain and distance: over {len(weeks)} weeks, pain averages {np.mean(hi):.1f}/10 in weeks "
                           f"above {mid:.0f} km and {np.mean(lo):.1f}/10 below, so {word} in longer weeks. "
                           "A pattern, not proof.")

    week = [e for e in morning if start <= e["date"] <= now]
    if len(week) < 3:
        out.append(f"Sleep and tiredness: not enough data yet ({len(week)} of 3 morning checks in 7 days).")
    else:
        sleep = float(np.mean([e["hours_slept"] for e in week]))
        tired = float(np.mean([e["tiredness"] for e in week]))
        out.append(f"Sleep and tiredness: averaged {sleep:.1f} h and {tired:.0f}/10 over {len(week)} mornings."
                   + (" That is short, so favour easy running." if sleep < 6.5 else ""))
    return out


def plan_pointers(runs: list[dict], today: pd.Timestamp) -> list[str]:
    """This week's race-plan long run against the longest run of the last 7 days."""
    cur = race_week_index(today.date())
    if cur is None or today.date() < PLAN_START:
        return []
    lng = RACE_WEEKS[cur][2]
    start = today - pd.Timedelta(days=6)
    recent = [m["distance_m"] / 1000 for m in runs if m.get("sport") != "walking"
              and start <= pd.Timestamp(local_date_str(m["start_time_utc"])) <= today]
    seen = f"your longest run in the last 7 days was {max(recent):.1f} km" if recent else "no run in the last 7 days"
    return [f"Plan week {cur + 1}: long run {lng}; {seen}."]


def record_pointers(path: Path, lines: list[str], today: str) -> list[dict]:
    """Keep one saved copy of each day's pointers, so they can be looked at again later."""
    from log_common import push, save_log
    try:
        entries = load_log(path)
    except (OSError, ValueError):
        return []
    if lines and not any(e["date"] == today for e in entries):
        entries = [*entries, {"date": today, "pointers": lines}]
        save_log(path, entries)
        push(path)
    return entries


def pointer_review(entry: dict, runs: list[dict], today: pd.Timestamp) -> str:
    """What happened to running distance in the 7 days after a saved pointer."""
    day = pd.Timestamp(entry["date"])
    if today < day + pd.Timedelta(days=7):
        return "Too soon to review."

    def total(a: pd.Timestamp, b: pd.Timestamp) -> float:
        return sum(m["distance_m"] / 1000 for m in runs if m.get("sport") != "walking"
                   and a <= pd.Timestamp(local_date_str(m["start_time_utc"])) <= b)
    before = total(day - pd.Timedelta(days=6), day)
    after = total(day + pd.Timedelta(days=1), day + pd.Timedelta(days=7))
    return f"Distance: {before:.1f} km in the 7 days up to then, {after:.1f} km in the 7 days after."


def render_next_steps(runs: list[dict], sets: pd.DataFrame | None) -> None:
    section("What to do next")
    today = pd.Timestamp(local_date_str(pd.Timestamp.now(tz="UTC")))
    lines = next_steps(runs, sets, unread_strava_runs(runs), today)
    try:
        lines += plan_pointers(runs, today)
        lines += recovery_pointers(runs, _coach_log("pain_log.json"), _coach_log("morning_log.json"), today)
    except (OSError, ValueError, KeyError, TypeError):
        lines.append("Pain, sleep and plan pointers could not be read.")
    for line in lines:
        st.markdown(f'<div class="insight">{esc(line)}</div>', unsafe_allow_html=True)
    st.caption("Compares the last 7 days with the 4 weeks before, then your logs. The 10% and 30% limits are rules "
               "of thumb, not firm limits. Links between pain and distance need several weeks of logs and show a "
               "pattern, not a cause.")
    kept = record_pointers(DATA_ROOT / OWNER.lower() / "pointer_log.json", lines, f"{today:%Y-%m-%d}")
    if len(kept) > 1:
        with st.expander("Past pointers and what followed"):
            for e in reversed(kept[:-1][-8:]):
                st.markdown(f"**{e['date']}**  \n" + "  \n".join(e["pointers"]) + f"  \n*{pointer_review(e, runs, today)}*")


@st.cache_data(max_entries=4, show_spinner="Reading your long runs…")
def _long_run_cadence(run_ids: tuple[str, ...], db_changed: int) -> dict:
    """cadence_thirds for each run id. `db_changed` makes the result refresh after an upload."""
    store = ProfileStore(OWNER)
    saved = [r for r in run_ids if store.run_path(r).exists()]
    out = {r: cadence_thirds(store.load_run(r)) for r in saved}
    rest = [r for r in run_ids if r not in out]
    if rest and DB_PATH.exists():
        marks = ",".join("?" * len(rest))
        points = _query_db(f"SELECT run_id, time, cadence_spm, speed_ms FROM trackpoints WHERE run_id IN ({marks})",
                           tuple(rest))
        points["time"] = pd.to_datetime(points["time"], utc=True, format="ISO8601")
        for col in ("cadence_spm", "speed_ms"):
            points[col] = pd.to_numeric(points[col], errors="coerce")
        out.update({rid: cadence_thirds(g) for rid, g in points.groupby("run_id")})
    return out


def render_long_cadence(runs: list[dict], since: str) -> None:
    section("Cadence on long runs: first third and last third")
    chosen = [m for m in long_runs(runs) if local_date_str(m["start_time_utc"]) >= since]
    found = _long_run_cadence(tuple(m["run_id"] for m in chosen),
                              DB_PATH.stat().st_mtime_ns if DB_PATH.exists() else 0)
    rows = [(local_date_str(m["start_time_utc"]), m["distance_m"] / 1000, found[m["run_id"]])
            for m in chosen if found.get(m["run_id"])]
    if not rows:
        st.caption("None of the long runs in this period has 15 minutes of running to measure.")
        return
    dates = [d for d, _, _ in rows]
    extra = [[km, c["last_spm"] - c["first_spm"], c["speed_change_pct"]] for _, km, c in rows]
    hover = ("%{x|%d %b %Y} · %{customdata[0]:.1f} km<br>%{y:.0f} steps per minute<br>"
             "Change %{customdata[1]:+.0f} · speed %{customdata[2]:+.0f}%<extra></extra>")
    fig = go.Figure()
    fig.add_scatter(x=[x for d in dates for x in (d, d, None)],
                    y=[y for _, _, c in rows for y in (c["first_spm"], c["last_spm"], None)],
                    mode="lines", line=dict(color=COLORS["muted"], width=2), hoverinfo="skip", showlegend=False)
    for key, label, color in (("first_spm", "First third", COLORS["muted"]), ("last_spm", "Last third", COLORS["hr"])):
        fig.add_scatter(x=dates, y=[c[key] for _, _, c in rows], mode="markers", name=label,
                        marker=dict(size=9, color=color), customdata=extra, hovertemplate=hover)
    show_chart(style_fig(fig, height=280), key="weeks_cadence")
    st.caption(f"{len(rows)} of {len(chosen)} long runs in this period have enough running to measure.")
    if len(rows) < 6:
        st.caption("Too few runs to show a pattern.")


def render_weeks(runs: list[dict], sets: pd.DataFrame | None) -> None:
    render_next_steps(runs, sets)
    km = weekly_running_distance(runs).set_index("week_start")
    long = long_run_progress(runs).set_index("week_start")
    table = km.join(long[["km", "change_pct"]].rename(columns={"km": "long_km"}))
    if sets is not None:
        work = sets[(sets["set_type"] != "warmup") & ~sets["exercise_title"].isin(CONDITIONING_EXERCISES)]
        day = pd.to_datetime(work["date"])
        lifted = (day - pd.to_timedelta(day.dt.weekday, unit="D")).dt.strftime("%Y-%m-%d").value_counts()
        table = table.join(lifted.rename("lift_sets"), how="outer")
    if table.empty:
        empty_state("Nothing to show", "Add runs or a Hevy export first.")
        return
    every = pd.date_range(table.index.min(), table.index.max(), freq="7D").strftime("%Y-%m-%d")
    table = table.reindex(every)
    for col in ("km", "runs", "long_km", "lift_sets"):
        if col in table:
            table[col] = table[col].fillna(0)

    span = seg("Period", ["12 weeks", "26 weeks", "All"], key="weeks_span", hide_label=True)
    shown = table if span == "All" else table.tail(int(span.split()[0]))
    section("Running distance")
    _bar(shown.index, shown["km"], "km", COLORS["pace"], "weeks_km")
    section("Long run")
    _bar(shown.index, shown["long_km"], "km", COLORS["outdoor"], "weeks_long")
    render_long_cadence(runs, shown.index[0])
    if "lift_sets" in shown:
        section("Lifting sets")
        _bar(shown.index, shown["lift_sets"], "sets", COLORS["cal"], "weeks_sets")

    section("Week by week")
    out = shown.iloc[::-1]
    view = {"Week of": out.index, "km": out["km"].round(1), "Runs": out["runs"].astype(int),
            "Long run": out["long_km"].round(1), "Change %": out["change_pct"].round(0)}
    if "lift_sets" in out:
        view["Lift sets"] = out["lift_sets"].astype(int)
    st.dataframe(pd.DataFrame(view), hide_index=True, **full_width(st.dataframe))
    st.caption("Weeks start on Monday. Change compares the long run with the best of the previous 4 weeks. "
               "The latest week may be unfinished.")


def lift_jumps(sets: pd.DataFrame, limit: float = 0.35) -> pd.DataFrame:
    """Workouts whose estimated 1RM moved more than `limit` from the time before. Newest first."""
    rows = []
    for name in sets["exercise_title"].unique():
        done = lift_sessions(sets, name).dropna(subset=["est_1rm"])
        before = done["est_1rm"].shift()
        for i in done.index[(done["est_1rm"] / before - 1).abs() > limit]:
            rows.append({"date": done.at[i, "start_time"], "exercise": name,
                         "before": before[i], "after": done.at[i, "est_1rm"]})
    cols = ["date", "exercise", "before", "after"]
    return pd.DataFrame(rows, columns=cols).sort_values("date", ascending=False, ignore_index=True)


def odd_runs(runs: list[dict]) -> list[tuple[dict, str]]:
    """Runs whose figures look wrong or are missing."""
    out = []
    for m in runs:
        km = m["distance_m"] / 1000
        pace = m["duration_sec"] / km if km > 0 else 0
        if km < 0.5:
            out.append((m, "shorter than 0.5 km"))
        elif not 180 <= pace <= 900:
            out.append((m, "pace faster than 3:00 or slower than 15:00 per km"))
        elif not _has_hr(m):
            out.append((m, "no heart rate"))
    return out


def unread_strava_runs(history: list[dict]) -> list[str]:
    """Runs listed by Strava that did not make it into the database."""
    if not history:
        return []
    listed = _db_table("strava_listed")
    if listed is None:
        indexes = sorted(Path("my-data").glob("strava_*/activities.csv"), key=lambda p: p.stat().st_mtime)
        if not indexes:
            return []
        listed = pd.read_csv(indexes[-1], encoding="utf-8-sig")
    listed = listed[listed["Activity Type"].astype(str).str.contains("run", case=False)]
    read = {m.get("file_name") for m in history}
    return [f"{r['Activity Date']} · {r['Distance']} km" for _, r in listed.iterrows()
            if not isinstance(r["Filename"], str) or Path(r["Filename"]).name.removesuffix(".gz") not in read]


def _problem_table(title: str, rows: list[dict], note: str) -> None:
    section(f"{title} ({len(rows)})")
    st.caption(note)
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, **full_width(st.dataframe))


def render_problems(history: list[dict], saved: list[dict], runs: list[dict], sets: pd.DataFrame | None) -> None:
    _problem_table("Strava runs that could not be read", [{"Run": r} for r in unread_strava_runs(history)],
                   "Their files have no recorded points, so they are missing from every total.")
    _problem_table("Runs with odd or missing figures",
                   [{"Date": local_date_str(m["start_time_utc"]), "km": round(m["distance_m"] / 1000, 2),
                     "Problem": why} for m, why in reversed(odd_runs(runs))],
                   "Worth checking before trusting trends.")
    if history:
        only_app = [m for m in saved if not find_duplicate(m, history)]
        _problem_table("Saved in the app but not in the Strava export",
                       [{"Date": local_date_str(m["start_time_utc"]), "km": round(m["distance_m"] / 1000, 2)}
                        for m in only_app], "They are still counted here.")
    if sets is None:
        return
    known = {n for names in MUSCLE_EXERCISES.values() for n in names} | set(CONDITIONING_EXERCISES)
    _problem_table("Exercises with no muscle group",
                   [{"Exercise": n} for n in sorted(set(sets["exercise_title"]) - known)],
                   "Add these to the muscle list so their sets are counted properly.")
    _problem_table("Big jumps in lifting strength",
                   [{"Date": r.date.strftime("%d %b %Y"), "Exercise": r.exercise,
                     "Before kg": round(r.before, 1), "After kg": round(r.after, 1)}
                    for r in lift_jumps(sets).itertuples()],
                   "Estimated 1RM moved over 35% in one go. Often a different machine, sometimes a typing mistake.")


def load_dashboard_sets() -> pd.DataFrame | None:
    stored = _db_table("lifting_sets")
    if stored is not None:
        stored["start_time"] = pd.to_datetime(stored["start_time"], format="ISO8601")
        return stored
    files = sorted(Path("my-data").glob("Hevy*.csv"), key=lambda p: p.stat().st_mtime)
    if not files:
        return None
    try:
        return parse_hevy_csv(files[-1].read_bytes())
    except ValueError as exc:
        st.error(f"{files[-1].name}: {exc}")
        return None


def compare_blocks(a, b, min_n: int = 4) -> dict:
    """Average of block B minus average of block A, with a 95% range (Welch's t-interval).

    verdict is "higher" or "lower" only if the whole range is on one side of zero.
    """
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    a, b = a[~np.isnan(a)], b[~np.isnan(b)]
    out = {"n_a": len(a), "n_b": len(b), "verdict": "not enough data"}
    if len(a) < min_n or len(b) < min_n:
        return out
    va, vb = a.var(ddof=1) / len(a), b.var(ddof=1) / len(b)
    diff = b.mean() - a.mean()
    half = 0.0
    if va + vb > 0:
        freedom = (va + vb) ** 2 / (va ** 2 / (len(a) - 1) + vb ** 2 / (len(b) - 1))
        half = float(stats.t.ppf(0.975, freedom)) * math.sqrt(va + vb)
    low, high = diff - half, diff + half
    verdict = "higher" if low > 0 else "lower" if high < 0 else "no clear difference"
    if va + vb == 0:
        verdict = "no margin"  # identical values say nothing about how sure we can be
    out.update(mean_a=float(a.mean()), mean_b=float(b.mean()), diff=float(diff),
               low=float(low), high=float(high), verdict=verdict)
    return out


# Fixed wording for the verdicts. Only the numbers and words in {braces} change; no AI writes these.
VERDICT_TEMPLATES = {
    "not enough data": "Not enough data: each block needs at least 4 values (block A has {n_a}, block B has {n_b}).",
    "clear": "Block B averaged {size} {unit} {direction} per {per} than block A, and the margin of uncertainty "
             "({low} to {high} {unit}) does not include zero, so there is a clear difference.",
    "unclear": "Block B averaged {size} {unit} {direction} per {per} than block A, but the margin of uncertainty "
               "({low} to {high} {unit}) includes zero, so there is no clear difference.",
    "no margin": "Block B averaged {size} {unit} {direction} per {per} than block A. Every value within each "
                 "block was the same, so a margin of uncertainty cannot be estimated.",
    "matters": "The whole margin is at least the {smallest} {unit} that matters to you.",
    "too small": "The whole margin is smaller than the {smallest} {unit} that matters to you.",
    "unsure": "It is not yet clear whether the difference reaches the {smallest} {unit} that matters to you.",
}


def explain_comparison(r: dict, unit: str, per: str, smallest: float | None = None) -> str:
    """The result of compare_blocks as sentences from VERDICT_TEMPLATES."""
    if r["verdict"] == "not enough data":
        return VERDICT_TEMPLATES["not enough data"].format(n_a=r["n_a"], n_b=r["n_b"])
    if r["verdict"] == "no margin":
        return VERDICT_TEMPLATES["no margin"].format(size=f"{abs(r['diff']):.1f}", unit=unit, per=per,
                                                     direction="more" if r["diff"] >= 0 else "less")
    clear = r["verdict"] != "no clear difference"
    # a second decimal when one would round an end of a clear margin to zero
    ends = (abs(r["low"]), abs(r["high"]))
    near_smallest = bool(smallest) and any(abs(end - smallest) < 0.05 for end in ends)
    places = 2 if near_smallest or (clear and min(ends) < 0.05) else 1
    text = VERDICT_TEMPLATES["clear" if clear else "unclear"].format(
        size=f"{abs(r['diff']):.{places}f}", unit=unit, per=per,
        direction="more" if r["diff"] >= 0 else "less",
        low=f"{r['low']:+.{places}f}", high=f"{r['high']:+.{places}f}")
    if smallest:
        if r["low"] >= smallest or r["high"] <= -smallest:
            key = "matters"
        elif -smallest < r["low"] and r["high"] < smallest:
            key = "too small"
        else:
            key = "unsure"
        text += " " + VERDICT_TEMPLATES[key].format(smallest=f"{smallest:g}", unit=unit)
    return text


def block_values(series: pd.Series, start: date, end: date, weekly: bool) -> pd.Series:
    """Values dated inside a block. A week counts only if all 7 of its days are inside."""
    last = pd.Timestamp(end) - pd.Timedelta(days=6 if weekly else 0)
    day = series.index.normalize()
    return series[(day >= pd.Timestamp(start)) & (day <= last)]


def render_compare(runs: list[dict], sets: pd.DataFrame | None) -> None:
    measures: dict[str, tuple] = {}  # label -> (series indexed by date, unit, one value per week?)
    if runs:
        for label, table in (("Weekly running distance", weekly_running_distance(runs)),
                             ("Long run distance", long_run_progress(runs))):
            if not table.empty:
                measures[label] = (table.set_index(pd.to_datetime(table["week_start"]))["km"], "km", True)
    if sets is not None:
        counts = sets.groupby("exercise_title")["start_time"].nunique().sort_values(ascending=False, kind="stable")
        for name in counts.index:
            done = lift_sessions(sets, name).dropna(subset=["est_1rm"])
            if len(done) >= 8:
                measures[f"Estimated 1RM: {name}"] = (done.set_index("start_time")["est_1rm"], "kg", False)
    if not measures:
        empty_state("Nothing to compare yet", "Add runs or a Hevy export first.")
        return
    label = st.selectbox("What to compare", list(measures), key="cmp_measure")
    series, unit, weekly = measures[label]
    per = "week" if weekly else "session"
    no_run_weeks = None
    if weekly:
        # up to the last finished week: an unfinished one would look like a drop, and
        # weeks off since the latest run must not vanish
        today = pd.Timestamp(local_date_str(pd.Timestamp.now(tz="UTC")))
        last_week = today - pd.Timedelta(days=today.weekday() + 7)
        if series.index.min() > last_week:
            empty_state("Nothing to compare yet", "No full week of running has finished.")
            return
        series = series.reindex(pd.date_range(series.index.min(), last_week, freq="7D"), fill_value=0)
        last = (last_week + pd.Timedelta(days=6)).date()
        if label == "Long run distance":  # a week without a run has no long run
            no_run_weeks, series, per = series[series == 0], series[series > 0], "long run"
    else:
        last = series.index.max().date()
    b_start = last - timedelta(days=55)
    blocks = []
    for name, start, end in (("A", b_start - timedelta(days=56), b_start - timedelta(days=1)), ("B", b_start, last)):
        c1, c2 = st.columns(2)
        blocks.append((c1.date_input(f"Block {name} from", start, key=f"cmp_{label}_{name}_from"),
                       c2.date_input(f"Block {name} to", end, key=f"cmp_{label}_{name}_to")))
    smallest = st.number_input(f"Smallest difference that matters to you ({unit}, optional)",
                               min_value=0.0, value=None, step=0.5, key=f"cmp_{label}_smallest")
    (a_from, a_to), (b_from, b_to) = blocks
    if a_from > a_to or b_from > b_to or (a_from <= b_to and b_from <= a_to):
        st.error("Each block must start before it ends, and the two blocks must not overlap.")
        return
    a, b = block_values(series, a_from, a_to, weekly), block_values(series, b_from, b_to, weekly)
    st.markdown(f'<div class="insight">{esc(explain_comparison(compare_blocks(a, b), unit, per, smallest))}</div>',
                unsafe_allow_html=True)
    if label == "Weekly running distance":
        st.caption("Weeks with no recorded run count as 0 km. A week you haven't uploaded yet looks the same.")
    elif no_run_weeks is not None:
        left_out = [len(block_values(no_run_weeks, start, end, True)) for start, end in blocks]
        if any(left_out):
            st.caption(f"Left out, no recorded run: {left_out[0]} week(s) in block A, {left_out[1]} in block B.")
    if len(a) or len(b):
        fig = go.Figure()
        for name, values, color in (("Block A", a, COLORS["muted"]), ("Block B", b, COLORS["pace"])):
            fig.add_scatter(x=values.index, y=values.values, mode="markers", name=name,
                            marker=dict(size=9, color=color))
        show_chart(style_fig(fig, height=260), key="cmp_chart")
    st.caption("The range is a 95% range that assumes each week or session is unrelated to the one before. "
               "Training comes in good and bad stretches, so a clear result can be luck much more often than "
               "1 time in 20. It cannot say why the blocks differ: sleep, illness, heat or a different gym "
               "machine can all do it.")


# ---------------------------------------------------------------------------
# Weekly report: fixed sentences around figures the app calculates. No AI writes any of it.
# ---------------------------------------------------------------------------
def _short_day(d: date) -> str:
    return f"{d.day} {d:%b}"


def _num(v: float) -> str:
    return f"{round(float(v), 1):g}"


def _times(n: float) -> str:
    return "once" if n == 1 else f"{_num(n)} times"


def _count(n: float, word: str) -> str:
    return f"{_num(n)} {word}" if n == 1 else f"{_num(n)} {word}s"


def report_running(runs: list[dict], unread: list[str], start: date, points) -> list[str]:
    """The week starting on Monday `start` against the 4 weeks before it."""
    end, base = start + timedelta(days=6), start - timedelta(days=28)
    dated = [(date.fromisoformat(local_date_str(m["start_time_utc"])), m)
             for m in runs if m.get("sport") != "walking"]
    week = sorted((x for x in dated if start <= x[0] <= end), key=lambda x: pd.Timestamp(x[1]["start_time_utc"]))
    before = [m for d, m in dated if base <= d < start]
    out = []
    if week:
        km = sum(m["distance_m"] for _, m in week) / 1000
        seconds = sum(m["duration_sec"] for _, m in week)
        out.append(f"- You ran {_times(len(week))}, {km:.1f} km in total, in {sec_to_hms_str(seconds)}.")
    else:
        out.append("- No run recorded this week.")
    if not dated or min(d for d, _ in dated) > base:
        out.append("- There is not enough history yet to say what a usual week is (it needs the 4 weeks before).")
    else:
        usual = sum(m["distance_m"] for m in before) / 4000
        out.append(f"- Your usual week over the 4 weeks before was {usual:.1f} km "
                   f"({_count(len(before), 'run')} in those 4 weeks).")
        if week and before:
            long = max(m["distance_m"] for _, m in week) / 1000
            best = max(m["distance_m"] for m in before) / 1000
            change = round((long / best - 1) * 100) if best > 0 else 0
            against = ("about the same as" if change == 0
                       else f"{abs(change)}% {'longer' if change > 0 else 'shorter'} than")
            out.append(f"- Your longest run was {long:.1f} km, {against} your best of the 4 weeks before "
                       f"({best:.1f} km).")
    missing = pd.to_datetime([u.split(" · ")[0] for u in unread], format="%b %d, %Y, %I:%M:%S %p", errors="coerce")
    for first, last, where in ((start, end, "this week"), (base, start - timedelta(days=1), "the 4 weeks before")):
        count = int(((missing >= pd.Timestamp(first)) & (missing < pd.Timestamp(last) + pd.Timedelta(days=1))).sum())
        if count:
            out.append(f"- {_count(count, 'Strava run')} from {where} could not be read, "
                       "so the figures for that time may be too low.")
    if not week:
        return out

    out += ["", "| Date | Distance | Time | Pace /km | Average heart rate |", "|---|---|---|---|---|"]
    measured, not_measured = [], []
    for day, m in week:
        out.append(f"| {_short_day(day)} | {m['distance_m'] / 1000:.1f} km | {sec_to_hms_str(m['duration_sec'])} "
                   f"| {_pace(m)} | {format(m['avg_hr'], '.0f') if _has_hr(m) else '—'} |")
        try:
            drift = heart_rate_drift(points(m["run_id"]))
        except Exception:  # a run without readings must not stop the report
            drift = None
        if drift is None:
            not_measured.append(_short_day(day))
        else:
            measured.append(f"{drift:.1f}% on {_short_day(day)}")
    out.append("")
    if measured:
        out.append(f"Heart-rate drift: {', '.join(measured)}.")
    if not_measured:
        out.append(f"Heart-rate drift could not be measured on {', '.join(not_measured)} "
                   "(it needs 15 minutes of running with heart rate after the warm-up).")
    return out


def report_lifting(sets: pd.DataFrame | None, start: date) -> list[str]:
    """Workouts and sets against the 4 weeks before; best estimated 1RM against the 8 weeks before."""
    if sets is None or sets.empty:
        return ["- No lifting data."]
    # a column with no values comes out of the database as None rather than a blank number
    sets = sets.assign(**{c: pd.to_numeric(sets[c], errors="coerce") for c in ("weight_kg", "reps")})
    day = pd.to_datetime(sets["date"])
    first, base = pd.Timestamp(start), pd.Timestamp(start) - pd.Timedelta(days=28)
    working = sets["set_type"] != "warmup"
    week = sets[working & (day >= first) & (day < first + pd.Timedelta(days=7))]
    before = sets[working & (day >= base) & (day < first)]
    out = []
    if week.empty:
        out.append("- No workout recorded this week.")
    else:
        out.append(f"- You did {_count(week['start_time'].nunique(), 'workout')} with "
                   f"{_count(len(week), 'working set')}.")
    if day.min() > base:
        out.append("- There is not enough history yet to say what a usual week is (it needs the 4 weeks before).")
    else:
        workouts, per_week = before["start_time"].nunique() / 4, len(before) / 4
        out.append(f"- Your usual week over the 4 weeks before was {_count(workouts, 'workout')} and "
                   f"{_count(per_week, 'working set')}.")
        if not week.empty:
            now = weekly_sets_per_muscle(week).groupby("muscle")["sets"].sum()
            usual = weekly_sets_per_muscle(before).groupby("muscle")["sets"].sum() / 4
            low = sorted(((u, m) for m, u in usual.items()
                          if m != "Unmapped" and u >= 2 and now.get(m, 0) < u / 2), key=lambda x: (-x[0], x[1]))
            out.append("- Muscles at less than half their usual sets: "
                       + (", ".join(f"{m} {_num(now.get(m, 0))} (usually {_num(u)})" for u, m in low) or "none")
                       + ".")
    if week.empty:
        return out

    earlier = sets[working & (day >= first - pd.Timedelta(weeks=8)) & (day < first)]
    best_now = week.assign(e=estimate_1rm(week)).groupby("exercise_title")["e"].max().dropna()
    best_before = earlier.assign(e=estimate_1rm(earlier)).groupby("exercise_title")["e"].max().dropna()
    if best_now.empty:
        return out
    groups: dict[str, list[str]] = {"Higher": [], "Lower": [], "Same": [], "Nothing to compare": []}
    for name, value in best_now.items():
        old = best_before.get(name)
        if old is None:
            groups["Nothing to compare"].append(f"{name} {value:.1f} kg")
            continue
        # compare what is shown, so "26.0 kg (was 26.0)" is never called higher or lower
        shown, was = round(float(value), 1), round(float(old), 1)
        key = "Higher" if shown > was else "Lower" if shown < was else "Same"
        groups[key].append(f"{name} {shown:.1f} kg (was {was:.1f})")
    out += ["", "**Estimated 1RM, this week's best against the best of the 8 weeks before**", ""]
    out += [f"- {key}: {', '.join(items)}." for key, items in groups.items() if items]
    out += ["", "One week against the best of eight will often look lower. "
                "Machines at different gyms may not match."]
    return out


def report_logs(start: date) -> list[str]:
    since, until = start.isoformat(), (start + timedelta(days=6)).isoformat()

    def experiments() -> list[str]:
        out = []
        for c in _coach_log("experiments.json"):
            if not c.get("started"):
                continue
            end = (date.fromisoformat(c["started"]) + timedelta(weeks=c["weeks"], days=-1)).isoformat()
            if c["started"] <= until and end >= since:
                out.append(f"  - {_one_line(c['question'])} Changing: {_one_line(c['change'])}. "
                           f"Measured by: {_one_line(c['measure'])}. {c['started']} to {end}.")
        return out

    out = []
    for title, build in (
            ("Pain after running", lambda: coach_pain(since, until)),
            ("Morning check", lambda: coach_morning(since, until)),
            ("Rehab exercises",
             lambda: coach_rehab(since, until) if _coach_log("rehab_log.json", since, until) else []),
            ("Experiments running", experiments)):
        try:
            lines = build()
        except Exception:  # one unreadable log must not stop the report
            out.append(f"- {title}: could not be read.")
            continue
        out.append(f"- {title}:" if lines else f"- {title}: nothing recorded on this computer.")
        out += lines
    return out


def weekly_report(runs: list[dict], sets: pd.DataFrame | None, unread: list[str], start: date, points) -> str:
    """The report for the week starting on Monday `start`, as Markdown."""
    end = start + timedelta(days=6)
    newest = []
    if runs:
        newest.append("run on " + _short_day(max(date.fromisoformat(local_date_str(m["start_time_utc"]))
                                                 for m in runs)))
    if sets is not None and not sets.empty:
        newest.append("workout on " + _short_day(pd.to_datetime(sets["date"]).max().date()))
    first = _short_day(start) if start.year == end.year else f"{_short_day(start)} {start.year}"
    out = [f"### Week of {first} to {_short_day(end)} {end.year}"]
    if newest:
        out += ["", f"*Newest data: {', '.join(newest)}. If you have trained since, upload newer exports.*"]
    out += ["", "#### Running", "", *report_running(runs, unread, start, points),
            "", "#### Lifting", "", *report_lifting(sets, start),
            "", "#### Pain, morning check, rehab and experiments", "", *report_logs(start)]
    return "\n".join(out) + "\n"


def render_report(history: list[dict], runs: list[dict], sets: pd.DataFrame | None) -> None:
    days = [date.fromisoformat(local_date_str(m["start_time_utc"])) for m in runs]
    if sets is not None and not sets.empty:
        days.append(pd.to_datetime(sets["date"]).min().date())
    today = date.fromisoformat(local_date_str(pd.Timestamp.now(tz="UTC")))
    last = today - timedelta(days=today.weekday() + 7)  # the last week that has finished
    if not days or min(days) > last + timedelta(days=6):
        empty_state("No report yet", "A report needs a finished week with a run or a workout in your history.")
        return
    weeks = [last - timedelta(weeks=i) for i in range(min((last - min(days)).days // 7 + 2, 52))]
    weeks = [w for w in weeks if w + timedelta(days=6) >= min(days)]
    start = st.selectbox("Week", weeks, key="report_week",
                         format_func=lambda w: f"{_short_day(w)} to {_short_day(w + timedelta(days=6))} {w.year}")
    text = weekly_report(runs, sets, unread_strava_runs(history), start, dashboard_run_points)
    st.markdown(text)
    st.download_button("⬇️ Download this report", data=text.encode("utf-8"),
                       file_name=f"weekly_report_{start.isoformat()}.md", mime="text/markdown", key="report_download")
    st.caption("Fixed sentences around figures the app calculates; no AI writes any of it. The file includes your "
               "pain, rehab and other log entries, so check it before sharing.")


def render_dashboard() -> None:
    st.markdown('<p class="app-title" style="margin-bottom:1rem"><span class="pulse">♥</span>Training dashboard</p>', unsafe_allow_html=True)
    render_nav("Dashboard")
    render_import()
    sets = load_dashboard_sets()
    history, saved = dashboard_runs()
    runs = combine_runs(history, saved)
    t_lifts, t_runs, t_weeks, t_report, t_compare, t_problems = st.tabs(
        ["Lifts", "Runs", "Weeks", "Weekly report", "Compare", "Data problems"])
    with t_lifts:
        render_lifts(sets)
    with t_runs:
        render_runs(runs)
    with t_weeks:
        render_weeks(runs, sets)
    with t_report:
        render_report(history, runs, sets)
    with t_compare:
        render_compare(runs, sets)
    with t_problems:
        render_problems(history, saved, runs, sets)


# ---------------------------------------------------------------------------
# Tab: Race (half-marathon training plan, read-only)
# ---------------------------------------------------------------------------
RACE_DATE = date(2027, 3, 21)
RACE_NAME = "2XU Half Marathon"
PLAN_START = date(2026, 12, 14)  # Monday of week 1

# (threshold, easy, long, long km, tag): the same plan, week by week
RACE_DONE = "✓ Done"  # week 1's threshold was run early, on Sat 12 Dec
RACE_CAL = "Calibration"  # replaces that week's Tuesday threshold run (weeks 4, 8 and 13)
RACE_WEEKS = [
    (RACE_DONE, "20 min", "8 km", 8, ""),
    ("4 × 1 km", "25 min", "8 km", 8, ""),
    ("5 × 1 km", "30 min", "9 km", 9, ""),
    (RACE_CAL, "25 min", "7 km", 7, "Easier week"),
    ("5 × 1 km", "30 min", "9 km, last 2 @ 7:00", 9, ""),
    ("5 × 1 km", "35 min", "10 km, last 3 @ 7:00", 10, ""),
    ("3 × 2 km", "35 min", "11 km, last 3 @ 7:00", 11, ""),
    (RACE_CAL, "30 min", "9 km", 9, "Easier week"),
    ("3 × 2 km", "40 min", "12 km, last 4 @ 7:00", 12, ""),
    ("5 × 1 km", "40 min", "13.5 km, last 5 @ 7:00", 13.5, "Goal check"),
    ("3 × 2 km", "45 min", "15 km, last 6 @ 7:00", 15, ""),
    ("4 × 1 km", "45 min", "17 km, last 8 @ 7:00", 17, ""),
    (RACE_CAL, "30 min", "12 km, last 3 @ 7:00", 12, "Taper"),
    ("2 × 1 km", "20 min", "RACE", 21.1, "Race week"),
]
RACE_HOW = [
    ("Threshold", "Tuesday", "#F0624D",
     ["Warm up 10 min at 8.5 km/h", "1 km reps at 10.7 km/h", "2 km reps at 10.5 km/h",
      "2 min easy at 6.0 km/h between reps", "Cool down 5 min", "Treadmill, 1% incline · HR cap 178"]),
    ("Easy Z2", "Thursday", "#5BB5E8",
     ["Heart rate 140–153 bpm", "Never above 153", "Indoors, start at 8.5 km/h"]),
    ("Calibration", "Tuesday · W4, W8, W13", "#F2B84B",
     ["Replaces that week's threshold run. About 25 min on the treadmill, 1% incline",
      "5 min easy, then 5 min stages back-to-back at 8.5 → 9.5 → 10.5 → 11.5 km/h",
      "Upload it, then add it in the Calibrate tab to refresh your pace targets"]),
    ("Long run", "Saturday or Sunday", "#6FD39A",
     ["Easy, heart rate under 153", "“Last X @ 7:00” means finish with X km at 7:00/km", "Heart rate may go higher there"]),
]
RACE_RULES = [
    "Tired or sore: drop the threshold run first.",
    "Soleus pain that changes your stride, or lasts to the next morning: don't increase that week, tell your physio.",
    "No heavy legs the day before a threshold or long run.",
    "Week 10: if 7:00 pace feels hard, or heart rate goes past 167, treat 2:30 as a stretch goal.",
    "Runs over 75 min: practise drinking and gels.",
]


def race_week_index(today: date) -> int | None:
    """0-based plan week containing today. Before the plan starts: 0. After the race: None."""
    if today > RACE_DATE:
        return None
    return max(0, min(len(RACE_WEEKS) - 1, (today - PLAN_START).days // 7))


def render_race() -> None:
    today = date.fromisoformat(local_date_str(pd.Timestamp.now(tz="UTC")))
    days_left = (RACE_DATE - today).days
    cur = race_week_index(today)
    if days_left > 0:
        count = (f'<span class="rc-big">{days_left}</span><span class="rc-unit"> days to go</span>')
    elif days_left == 0:
        count = '<span class="rc-big">Today</span>'
    else:
        count = '<span class="rc-unit">Race done. Well run.</span>'
    if cur is None:
        status = ""
    elif today < PLAN_START:
        status = f'Plan starts Mon {PLAN_START.day} {PLAN_START:%b}'
    else:
        status = f'Now in week {cur + 1} of {len(RACE_WEEKS)}'
    st.markdown(
        f'<div class="hero race-hero"><div class="hero-zone"><b>{esc(RACE_NAME)}</b> · Sun {RACE_DATE.day} {RACE_DATE:%b %Y}</div>'
        f'<div class="hero-row">{count}</div>'
        f'<div class="rc-goal"><div><span>Goal</span><b>under 2:30</b></div>'
        f'<div><span>Race pace</span><b>7:00 /km</b></div></div>'
        f'<div class="rc-status">{status}</div></div>', unsafe_allow_html=True)

    if cur is not None:
        thr, easy, lng, _km, tag = RACE_WEEKS[cur]
        start = PLAN_START + timedelta(days=7 * cur)
        label = "Up next" if today < PLAN_START else "This week"
        section(f"{label} · W{cur + 1}")
        extra = f'<span class="rc-tag">{esc(tag)}</span>' if tag else ""
        if cur == len(RACE_WEEKS) - 1:
            sessions = [("Tue", "Threshold", "2 × 1 km", "#F0624D"), ("Thu", "Easy", "20 min", "#5BB5E8"),
                        ("Sun 21 Mar", "Race", "21.1 km", "#ECEAE4")]
        else:
            sessions = [("Sat 12 Dec" if thr == RACE_DONE else "Tue", "Calibration" if thr == RACE_CAL else "Threshold",
                         "25 min" if thr == RACE_CAL else thr, "#F2B84B" if thr == RACE_CAL else "#F0624D"),
                        ("Thu", "Easy Z2", easy, "#5BB5E8"),
                        ("Sat / Sun", "Long run", lng, "#6FD39A")]
        rows = "".join(
            f'<div class="rc-sess" style="--rc:{c}"><div class="rc-day">{esc(d)}</div>'
            f'<div class="rc-what"><b>{esc(w)}</b><span>{esc(v)}</span></div></div>' for d, w, v, c in sessions)
        st.markdown(f'<div class="rc-now"><div class="rc-now-h">Week of {start.day} {start:%b} {extra}</div>{rows}</div>',
                    unsafe_allow_html=True)

    section("How to do each run")
    cards = "".join(
        f'<div class="rc-how" style="--rc:{c}"><div class="rc-how-h"><b>{esc(n)}</b><span>{esc(d)}</span></div>'
        f'<ul>{"".join(f"<li>{esc(x)}</li>" for x in pts)}</ul></div>' for n, d, c, pts in RACE_HOW)
    st.markdown(cards, unsafe_allow_html=True)

    section("Long run build-up")
    top = max(w[3] for w in RACE_WEEKS[:-1])
    bars = []
    for i, (_t, _e, _l, km, tag) in enumerate(RACE_WEEKS):
        if i == len(RACE_WEEKS) - 1:
            bars.append(f'<div class="rc-bar{" now" if i == cur else ""}"><i class="race" style="height:100%"></i>'
                        f'<small>W{i + 1}</small></div>')
            continue
        cls = " now" if i == cur else (" past" if cur is not None and i < cur else "")
        dim = " easy" if tag in ("Easier week", "Taper") else ""
        bars.append(f'<div class="rc-bar{cls}"><em>{km:g}</em><i class="{dim.strip()}" style="height:{km / top * 78:.0f}%"></i>'
                    f'<small>W{i + 1}</small></div>')
    st.markdown(f'<div class="rc-bars">{"".join(bars)}</div>'
                '<div class="rc-note">Long run distance in km. Lighter bars are easier or taper weeks; the tall bar is race day (21.1 km).</div>',
                unsafe_allow_html=True)

    section("Week by week")
    out = []
    for i, (thr, easy, lng, _km, tag) in enumerate(RACE_WEEKS):
        start = PLAN_START + timedelta(days=7 * i)
        state = "" if cur is None else (" now" if i == cur else (" past" if i < cur else ""))
        tag_html = f'<span class="rc-tag">{esc(tag)}</span>' if tag else ""
        if i == len(RACE_WEEKS) - 1:
            body = (f'<div><span>Tue</span>2 × 1 km</div><div><span>Thu</span>20 min easy</div>'
                    f'<div><span>Sun 21 Mar</span><b>RACE</b></div>')
        else:
            body = (f'<div><span>Threshold</span>{"<b>Calibration</b>" if thr == RACE_CAL else esc(thr)}</div>'
                    f'<div><span>Easy</span>{esc(easy)}</div>'
                    f'<div><span>Long</span>{esc(lng)}</div>')
        out.append(f'<div class="rc-week{state}"><div class="rc-wk"><b>W{i + 1}</b><span>{start.day} {start:%b}</span></div>'
                   f'<div class="rc-body">{body}{tag_html}</div></div>')
    with st.expander("Show all 14 weeks", expanded=False):  # long scroll on a phone: tucked away
        st.markdown("".join(out), unsafe_allow_html=True)

    section("Race day")
    st.markdown(
        '<div class="rc-split">'
        '<div><span>km 0–3</span><b>7:10–7:15</b><small>/km, hold back</small></div>'
        '<div><span>km 3–18</span><b>≈ 7:00</b><small>/km, settle in</small></div>'
        '<div><span>km 18–end</span><b>Go</b><small>only if comfortable</small></div></div>', unsafe_allow_html=True)

    section("Rules")
    st.markdown('<ul class="rc-rules">' + "".join(f"<li>{esc(r)}</li>" for r in RACE_RULES) + "</ul>",
                unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# App entry point
# ---------------------------------------------------------------------------
@st.fragment
def sun_mode_toggle():
    """Sun mode switch. A fragment, so flipping it only redraws itself, not the whole page."""
    if st.toggle("Sun mode", value=False, key="sun_mode", help="Brighter text and stronger edges for reading in direct sunlight."):
        st.markdown(SUN_CSS, unsafe_allow_html=True)


def main() -> None:
    st.set_page_config(page_title="HR ↔ Pace Lab", page_icon="🫀", layout="centered", initial_sidebar_state="collapsed")
    st.markdown(CSS, unsafe_allow_html=True)
    profile = OWNER
    slug = PROFILES[profile]["slug"]
    warning = restore_history()
    if warning:
        st.warning(warning)
    meta_file = DATA_ROOT / slug / "runs_meta.json"
    hyd = _hydrate_once(slug, meta_file.stat().st_mtime_ns if meta_file.exists() else 0)
    if GitHubSync().enabled and not (DATA_ROOT / slug / ".pulled").exists():
        _hydrate_once.clear()  # GitHub wasn't reached: try again next time
    wanted = st.session_state.pop("_open_view", None)  # set by the nav buttons when coming from another page
    if wanted:
        st.query_params["view"] = wanted
    if st.query_params.get("view") == "dashboard":
        render_dashboard()
        return

    st.markdown('<span class="keep-row"></span><p class="app-title"><span class="pulse">♥</span>HR ↔ Pace Lab</p>', unsafe_allow_html=True)

    store = ProfileStore(profile)
    settings = store.load_settings()
    meta = store.load_meta()
    cal_points = store.load_calibration()
    with st.spinner("Crunching runs…"):
        clean_all = build_clean_dataset(store, meta, settings)
    zones = build_hr_zones(int(settings["hr_max"]), int(settings["hr_rest"]))

    sub_l, sub_r = st.columns([2.3, 1], vertical_alignment="center")
    with sub_l:
        dot = "#6FD39A" if store.gh.enabled else "#F2B84B"
        sync_txt = "GitHub sync" if store.gh.enabled else "On-device only"
        st.markdown(f'<span class="keep-row"></span><div class="app-sub"><span class="sync-dot" style="background:{dot}"></span>{esc(profile)} · '
                    f'{len(meta)} runs · {len(cal_points)} cal stages · {sync_txt}</div>', unsafe_allow_html=True)
    with sub_r:
        engineer = st.toggle("Engineer", value=False, key="engineer_mode")
        sun_mode_toggle()

    if fitdecode is None:
        st.warning("`fitdecode` isn't installed, so .fit uploads are disabled. Add it to requirements.txt.")
    if hyd.get("note") and not st.session_state.get(f"hyd_shown_{slug}"):
        st.toast(hyd["note"])
        st.session_state[f"hyd_shown_{slug}"] = True
    for key, fn in (("flash", st.success), ("flash_info", st.info), ("flash_warn", st.warning)):
        if st.session_state.get(key):
            fn(st.session_state.pop(key))
    for err in st.session_state.pop("flash_err", []) or []:
        st.error(err)

    render_nav("Home")
    try:
        morning_entries = load_log(Path("data/ian/morning_log.json"))
    except (OSError, ValueError):
        morning_entries = []
    render_today(pd.Timestamp.now(tz=app_tz()).date(), meta, morning_entries)

    with st.expander("Add runs", expanded=not meta and not cal_points):
        render_uploader(store, meta, profile)

    last_outdoor = next((m for m in reversed(meta) if not m.get("is_indoor") and m.get("start_lat") is not None), None)
    ctx = {
        "profile": profile, "slug": slug, "store": store, "settings": settings, "meta": meta,
        "meta_by_id": {m["run_id"]: m for m in meta}, "cal_points": cal_points, "clean_all": clean_all,
        "zones": zones, "engineer": engineer,
        "last_outdoor_loc": (last_outdoor["start_lat"], last_outdoor["start_lon"]) if last_outdoor else None,
    }

    t_plan, t_ins, t_cal, t_ai, t_data, t_race = st.tabs(["Plan", "Insights", "Calibrate", "Coach", "Data", "Race"])
    with t_plan:
        render_planner(ctx)
    with t_ins:
        view = seg("View", ["curve", "fitness", "run"], key=f"ins_view_{slug}", hide_label=True,
                   fmt=lambda o: {"curve": "HR curve", "fitness": "Fitness", "run": "Run detail"}[o])
        if view == "curve":
            if clean_all.empty:
                empty_state("No data yet", "Upload runs to explore your heart-rate curve.")
            else:
                render_curve(ctx)
        elif view == "fitness":
            render_fitness(ctx)
        else:
            render_run_detail(ctx)
    with t_cal:
        render_calibrate(ctx)
    with t_ai:
        render_coach(ctx)
    with t_data:
        render_data(ctx)
    with t_race:
        render_race()


main()
