"""Morning check: soreness, sleep and tiredness. One entry per day, copied to GitHub if sync is set up."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import streamlit as st

from log_common import date_box, delete_box, load_entries, save_and_refresh

LOG_PATH = Path("data/ian/morning_log.json")


def make_entry(day: date, soreness: int, hours: float | None, tired: int) -> dict:
    if not (0 <= soreness <= 10 and 0 <= tired <= 10):
        raise ValueError("Soreness and tiredness must be from 0 to 10.")
    if hours is None or not 0 <= hours <= 24:
        raise ValueError("Enter the hours you slept (0 to 24).")
    return {"date": day.isoformat(), "soreness": soreness, "hours_slept": hours, "tiredness": tired}


def put_entry(entries: list[dict], entry: dict) -> list[dict]:
    """Add the entry, replacing any for the same day. Oldest first."""
    kept = [e for e in entries if e["date"] != entry["date"]]
    return sorted(kept + [entry], key=lambda e: e["date"])


def main() -> None:
    entries = load_entries(LOG_PATH)
    if entries is None:
        return
    with st.form("morning_form"):
        day = date_box("Date", "morning_date", "morning_save")
        soreness = st.slider("Soreness (0 = none, 10 = worst)", 0, 10, 0)
        hours = st.number_input("Hours slept", min_value=0.0, max_value=24.0, value=None, step=0.5, placeholder="e.g. 7.5")
        tired = st.slider("How tired do you feel? (0 = fresh, 10 = exhausted)", 0, 10, 0)
        st.caption("Saving a second time for the same date replaces the first.")
        if st.form_submit_button("Save", type="primary", key="morning_save"):
            try:
                entry = make_entry(day, soreness, hours, tired)
            except ValueError as exc:
                st.error(str(exc))
            else:
                save_and_refresh(LOG_PATH, put_entry(entries, entry))

    st.subheader("History")
    if not entries:
        st.caption("No mornings logged yet. Saved entries appear here.")
        return
    st.dataframe([{"Date": e["date"], "Soreness": e["soreness"], "Hours slept": e["hours_slept"],
                   "Tiredness": e["tiredness"]} for e in reversed(entries)], hide_index=True)
    delete_box(LOG_PATH, entries, "date", lambda e: e["date"])

