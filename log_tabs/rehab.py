"""Rehab exercise log: exercise, sets, reps, weight and notes. Copied to GitHub if sync is set up."""
from __future__ import annotations

import uuid
from datetime import date
from pathlib import Path

import streamlit as st

from log_common import PHYSIO_EXERCISES, date_box, delete_box, load_entries, save_and_refresh

LOG_PATH = Path("data/ian/rehab_log.json")
NEW = "Something new…"


def make_entry(day: date, exercise: str, sets: int | None, reps: int | None,
               weight: float | None, notes: str) -> dict:
    exercise = " ".join(exercise.split())
    if not exercise:
        raise ValueError("Say which exercise you did.")
    if not sets or sets < 1 or not reps or reps < 1:
        raise ValueError("Enter at least 1 set and 1 rep.")
    return {"id": uuid.uuid4().hex, "date": day.isoformat(), "exercise": exercise, "sets": int(sets),
            "reps": int(reps), "weight_kg": weight, "notes": notes.strip()}


def known_exercises(entries: list[dict]) -> list[str]:
    """Names used before, most recent first."""
    return list(dict.fromkeys(e["exercise"] for e in reversed(entries)))


def exercise_choices(entries: list[dict]) -> list[str]:
    """The physio's exercises in the order given, then any others used before, A to Z.
    The order must not depend on what was logged last: that would switch the picker to another exercise after a save."""
    return list(dict.fromkeys([*PHYSIO_EXERCISES, *sorted(known_exercises(entries), key=str.lower)]))


def main() -> None:
    entries = load_entries(LOG_PATH)
    if entries is None:
        return
    # The picker sits outside the form so that choosing "new" shows the name box straight away.
    picked = st.selectbox("Exercise", [*exercise_choices(entries), NEW])
    with st.form("rehab_form", clear_on_submit=False):
        name = st.text_input("Exercise name", placeholder="e.g. calf raise") if picked == NEW else picked
        day = date_box("Date", "rehab_date", "rehab_save")
        a, b = st.columns(2)
        sets = a.number_input("Sets", min_value=1, max_value=50, value=None, step=1, placeholder="e.g. 3")
        reps = b.number_input("Reps (per set)", min_value=1, max_value=500, value=None, step=1, placeholder="e.g. 12")
        weight = st.number_input("Weight in kg (leave empty for body weight)", min_value=0.0,
                                 max_value=500.0, value=None, step=0.5, placeholder="body weight")
        notes = st.text_area("Notes", placeholder="e.g. left side only, felt stiff")
        if st.form_submit_button("Save", type="primary", key="rehab_save"):
            try:
                entry = make_entry(day, name, sets, reps, weight, notes)
            except ValueError as exc:
                st.error(str(exc))
            else:
                save_and_refresh(LOG_PATH, entries + [entry])

    st.subheader("History")
    if not entries:
        st.caption("No exercises logged yet. Saved entries appear here.")
        return
    newest = sorted(entries, key=lambda e: e["date"], reverse=True)
    st.dataframe([{"Date": e["date"], "Exercise": e["exercise"], "Sets": e["sets"], "Reps": e["reps"],
                   "kg": e["weight_kg"], "Notes": e["notes"]} for e in newest], hide_index=True)
    delete_box(LOG_PATH, entries, "id",
               lambda e: f"{e['date']} · {e['exercise']} · {e['sets']}×{e['reps']}")

