"""After-run pain log. Streamlit shows any file in pages/ as an extra page of the app.

It is kept apart from app.py on purpose, so the code that reads run and lifting files is not touched.
Entries are copied to GitHub if sync is set up.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import plotly.graph_objects as go
import streamlit as st

from log_common import date_box, delete_box, load_entries, save_and_refresh

LOG_PATH = Path("data/ian/pain_log.json")
GONE_LABELS = {None: "Not known yet", True: "Yes", False: "No"}


def make_entry(day: date, pain: int, where: str, km: float | None, shoes: str, gone: bool | None) -> dict:
    where, shoes = where.strip(), shoes.strip()
    if not 0 <= pain <= 10:
        raise ValueError("Pain must be from 0 to 10.")
    if pain > 0 and not where:
        raise ValueError("Say where it hurts.")
    if pain == 0 and (where or km is not None):
        raise ValueError("Pain is 0, but you filled in a place or kilometre. Move the pain slider, or clear those two boxes.")
    if pain == 0:
        gone = None  # nothing hurt, so there is nothing to follow up
    return {"id": uuid.uuid4().hex, "date": day.isoformat(), "pain": pain, "where": where,
            "start_km": km, "shoes": shoes, "gone_next_morning": gone}


def load_runs() -> list[tuple[date, float]]:
    """(Singapore date, km) of every run in the app and in the dashboard's history. Read only."""
    rows, entered = [], []
    meta = Path("data/ian/runs_meta.json")
    if meta.exists():
        for m in json.loads(meta.read_text(encoding="utf-8")):
            kmh = m.get("treadmill_kmh")  # the speed entered in Coach beats the watch's distance
            rows.append((m["start_time_utc"], kmh / 3.6 * m["duration_sec"] if kmh else m["distance_m"], m.get("sport")))
            if kmh:
                entered.append(datetime.fromisoformat(m["start_time_utc"]))
    history = Path("my-data.db")
    if history.exists():
        db = sqlite3.connect(history.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            rows += [r for r in db.execute("SELECT start_time_utc, distance_m, sport FROM runs")
                     if not any(abs((datetime.fromisoformat(r[0]) - t).total_seconds()) <= 90 for t in entered)]
        except sqlite3.OperationalError:
            pass  # no runs have been imported into it yet
        finally:
            db.close()
    zone = ZoneInfo("Asia/Singapore")
    return [(datetime.fromisoformat(start).astimezone(zone).date(), metres / 1000)
            for start, metres, sport in rows if sport != "walking"]


def long_run_pain(entries: list[dict], runs: list[tuple[date, float]]) -> list[dict]:
    """Pain log entries that belong to a long run (the longest run of its week). Oldest first."""
    longest: dict[date, tuple[float, date]] = {}
    for day, km in runs:
        week = day - timedelta(days=day.weekday())
        if week not in longest or km > longest[week][0]:
            longest[week] = (km, day)
    long_days = {day.isoformat(): km for km, day in longest.values()}
    return sorted(({**e, "run_km": long_days[e["date"]]} for e in entries if e["date"] in long_days),
                  key=lambda e: e["date"])


def pain_chart(entries: list[dict]) -> None:
    st.subheader("Where pain starts on long runs")
    rows = long_run_pain(entries, load_runs())
    places = sorted({e["where"].lower() for e in rows if e["pain"]})
    if len(places) > 1:
        place = st.selectbox("Show pain in", ["All places", *places])
        if place != "All places":
            rows = [e for e in rows if not e["pain"] or e["where"].lower() == place]
    if not rows:
        st.info("Nothing to chart yet. It needs a pain log entry on the same date as a long run "
                "(your longest run of that week) that has been uploaded.")
        return

    started = [e for e in rows if e["pain"] and e["start_km"] is not None]
    fig = go.Figure()
    fig.add_scatter(x=[e["date"] for e in rows], y=[e["run_km"] for e in rows], mode="markers",
                    name="How far you ran", marker=dict(size=13, symbol="line-ew", line=dict(width=3, color="#8D98A3")),
                    hovertemplate="%{x|%d %b %Y}<br>Ran %{y:.1f} km<extra></extra>")
    fig.add_scatter(x=[e["date"] for e in started], y=[e["start_km"] for e in started], mode="markers",
                    name="Where pain started", marker=dict(size=11, color="#F0624D"),
                    customdata=[[e["pain"], e["where"], e["shoes"]] for e in started],
                    hovertemplate="%{x|%d %b %Y}<br>Pain from km %{y:.1f}<br>%{customdata[0]}/10, "
                                  "%{customdata[1]}<br>%{customdata[2]}<extra></extra>")
    fig.update_layout(height=320, margin=dict(l=4, r=4, t=30, b=4), yaxis_title="Kilometre",
                      legend=dict(orientation="h", y=1.12), dragmode=False)
    fig.update_yaxes(rangemode="tozero")
    fig.update_xaxes(tickformat="%d %b")
    st.plotly_chart(fig, config={"displayModeBar": False})
    st.caption("A red dot is where pain began; the grey line is the run's length.")
    if len(started) < 6:
        st.warning(f"Only {len(started)} long run(s) with a pain starting point. That is too few to show a trend.")


def main() -> None:
    entries = load_entries(LOG_PATH)
    if entries is None:
        return

    waiting = [e for e in entries if e["pain"] > 0 and e["gone_next_morning"] is None]
    if waiting:
        st.subheader("Was it gone the next morning?")
        for e in waiting:
            st.write(f"{e['date']} · {e['where']} · pain {e['pain']}")
            yes, no = st.columns(2)
            answer = True if yes.button("Yes, gone", key=f"yes_{e['id']}") else None
            if no.button("No, still there", key=f"no_{e['id']}"):
                answer = False
            if answer is not None:
                e["gone_next_morning"] = answer
                save_and_refresh(LOG_PATH, entries)

    st.subheader("Log a run")
    last_shoes = entries[-1]["shoes"] if entries else ""
    with st.form("pain_form", clear_on_submit=False):
        day = date_box("Run date", "pain_date", "pain_save")
        pain = st.slider("Pain (0 = none, 10 = worst)", 0, 10, 0)
        where = st.text_input("Where does it hurt?", placeholder="e.g. left knee")
        km = st.number_input("Kilometre where it started", min_value=0.0, max_value=100.0, value=None, step=0.5, placeholder="optional, e.g. 3.5")
        shoes = st.text_input("Shoes", value=last_shoes)
        gone = st.radio("Gone by the next morning?", list(GONE_LABELS), format_func=GONE_LABELS.get,
                        horizontal=True)
        if st.form_submit_button("Save", type="primary", key="pain_save"):
            try:
                entry = make_entry(day, pain, where, km, shoes, gone)
            except ValueError as exc:
                st.error(str(exc))
            else:
                save_and_refresh(LOG_PATH, entries + [entry])

    if not entries:
        st.caption("No runs logged yet. Your history and pain chart appear here.")
        return
    pain_chart(entries)
    st.subheader("History")
    newest = sorted(entries, key=lambda e: e["date"], reverse=True)
    st.dataframe([{"Date": e["date"], "Pain": e["pain"], "Where": e["where"], "From km": e["start_km"],
                   "Shoes": e["shoes"],
                   "Gone next morning": GONE_LABELS[e["gone_next_morning"]] if e["pain"] else ""}
                  for e in newest], hide_index=True)
    delete_box(LOG_PATH, entries, "id", lambda e: f"{e['date']} · pain {e['pain']} {e['where']}")

