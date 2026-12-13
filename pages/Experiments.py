"""Experiment cards: write down the plan and save it, then start. Synced to GitHub if set up."""
from __future__ import annotations

import uuid
from datetime import date, timedelta
from pathlib import Path

import streamlit as st

from log_common import delete_box, save_and_refresh, start_page, today

LOG_PATH = Path("data/ian/experiments.json")


def make_card(question: str, change: str, measure: str, weeks: int | None, smallest: str) -> dict:
    texts = {"your question": question, "the one thing you change": change,
             "how you will measure it": measure, "the smallest difference that matters": smallest}
    missing = [name for name, text in texts.items() if not text.strip()]
    if not weeks or weeks < 1:
        missing.append("how long it runs")
    if missing:
        raise ValueError("Fill in " + ", ".join(missing) + ".")
    return {"id": uuid.uuid4().hex, "question": question.strip(), "change": change.strip(),
            "measure": measure.strip(), "weeks": int(weeks), "smallest_difference": smallest.strip(),
            "started": None}


def start_card(saved: list[dict], card_id: str, day: date) -> list[dict]:
    """Start a saved card. A card that was never saved, or has already started, is refused."""
    card = next((c for c in saved if c["id"] == card_id), None)
    if card is None:
        raise ValueError("Save the card before starting it.")
    if card["started"]:
        raise ValueError("This experiment has already started.")
    return [{**c, "started": day.isoformat()} if c["id"] == card_id else c for c in saved]


def end_date(card: dict) -> date:
    return date.fromisoformat(card["started"]) + timedelta(weeks=card["weeks"], days=-1)


def status(card: dict, day: date) -> str:
    if not card["started"]:
        return "Not started"
    left = (end_date(card) - day).days + 1
    if left <= 0:
        return f"Finished on {end_date(card):%d %b %Y}"
    return f"Running: {left} day(s) left, last day {end_date(card):%d %b %Y}"


def show_card(card: dict) -> None:
    # st.text shows exactly what was typed, without treating symbols as formatting
    for label, value in (("Question", card["question"]), ("The one thing I change", card["change"]),
                         ("How I will measure it", card["measure"]), ("How long", f"{card['weeks']} week(s)"),
                         ("Smallest difference that matters", card["smallest_difference"])):
        st.caption(label)
        st.text(value)


def main() -> None:
    cards = start_page("Experiments", "🧪", LOG_PATH)
    with st.form("card_form", clear_on_submit=False):
        question = st.text_input("My question", placeholder="e.g. Does slow lowering help my calf raises?")
        change = st.text_input("The one thing I change", placeholder="e.g. 3 seconds to lower each rep")
        measure = st.text_input("How I will measure it", placeholder="e.g. most calf raises in one set, Sundays")
        weeks = st.number_input("How long it runs (weeks)", min_value=1, max_value=52, value=None, step=1, placeholder="e.g. 6")
        smallest = st.text_input("Smallest difference that would matter to me", placeholder="e.g. 3 more reps")
        st.caption("Save the card first. Once an experiment starts, its card can't be edited.")
        if st.form_submit_button("Save card", type="primary"):
            try:
                card = make_card(question, change, measure, weeks, smallest)
            except ValueError as exc:
                st.error(str(exc))
            else:
                save_and_refresh(LOG_PATH, cards + [card], "Card saved. You can start it below.")

    if not cards:
        return
    st.subheader("My cards")
    running = [c for c in cards if c["started"] and end_date(c) >= today()]
    if running:
        st.info("An experiment is running. Starting another now makes it hard to tell which change did what.")
    for card in reversed(cards):
        with st.container(border=True):
            st.write(f"**{status(card, today())}**")
            show_card(card)
            if not card["started"] and st.button("Start experiment", key=f"start_{card['id']}"):
                save_and_refresh(LOG_PATH, start_card(cards, card["id"], today()), "Experiment started.")
    delete_box(LOG_PATH, cards, "id", lambda c: c["question"])


if __name__ == "__main__":
    main()
