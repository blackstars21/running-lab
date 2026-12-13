"""Visible navigation and the "Today" card, shared by the main app, the dashboard and the log pages."""
from __future__ import annotations

from datetime import date

import streamlit as st

# (label, address). Plain links in one wrapping row: columns would stack into a tall list on a phone.
LINKS = [
    ("Home", "./"),
    ("Dashboard", "./?view=dashboard"),
    ("Morning", "./Morning_check"),
    ("Pain", "./Pain_log"),
    ("Rehab", "./Rehab_log"),
    ("Experiments", "./Experiments"),
]
PAGE_TITLES = {"Morning check": "Morning", "After-run pain log": "Pain", "Rehab log": "Rehab"}
PAGE_ADDRESS = dict(LINKS)
NAV_CSS = ("<style>.navrow{display:flex;flex-wrap:wrap;gap:.35rem .5rem;margin:.2rem 0 .8rem}"
           ".navrow a,.navrow b{padding:.2rem .65rem;border-radius:999px;font-size:.85rem;text-decoration:none;"
           "border:1px solid #2a3238;color:inherit}.navrow b{background:#ECEAE4;color:#0F1316;border-color:#ECEAE4}</style>")


def render_nav(current: str) -> None:
    """A row of links to every part of the app, so nothing hides behind the closed side menu."""
    current = PAGE_TITLES.get(current, current)
    items = "".join(f"<b>{label}</b>" if label == current else f'<a href="{href}" target="_self">{label}</a>'
                    for label, href in LINKS)
    st.markdown(f'{NAV_CSS}<div class="navrow">{items}</div>', unsafe_allow_html=True)


def day_word(days: int) -> str:
    return {0: "today", 1: "yesterday"}.get(days, f"{days} days ago")


def today_lines(today: date, meta: list[dict], morning: list[dict]) -> list[tuple[str, str, str | None]]:
    """What matters today as (icon, sentence, page to open or None). Pure, so it can be tested."""
    out: list[tuple[str, str, str | None]] = []
    mine = [e for e in morning if e.get("date") == today.isoformat()]
    if mine:
        e = mine[-1]
        out.append(("✅", f"Morning check done: soreness {e['soreness']}/10, slept {e['hours_slept']:g} h, "
                          f"tiredness {e['tiredness']}/10.", None))
    else:
        out.append(("🌅", "Morning check not logged yet today (30 seconds).", "Morning"))

    runs = [m for m in meta if m.get("run_date") and m.get("sport") != "walking"]
    if not runs:
        out.append(("🏃", "No runs yet. Open “Add runs” below and upload a .fit, .tcx or .gpx file from your watch.", None))
    else:
        last = max(runs, key=lambda m: (m["run_date"], m.get("start_time_utc", "")))
        days = (today - date.fromisoformat(last["run_date"])).days
        bits = [f"{last['distance_m'] / 1000:.1f} km", f"{last['duration_sec'] / 60:.0f} min"]
        if last.get("avg_hr"):
            bits.append(f"average heart rate {last['avg_hr']:.0f}")
        if last.get("is_indoor"):
            bits.append("treadmill")
        out.append(("🏃", f"Last run {day_word(max(days, 0))} ({last['run_date']}): " + ", ".join(bits) + ".", None))
    return out


def render_today(today: date, meta: list[dict], morning: list[dict]) -> None:
    with st.container(border=True):
        st.markdown("**Today**")
        for icon, text, page in today_lines(today, meta, morning):
            link = f" [Open]({PAGE_ADDRESS[page]})" if page else ""
            st.markdown(f"{icon} {text}{link}")
        st.markdown("[Open the dashboard](./?view=dashboard) for what to do next, the weekly report and lifting.")
