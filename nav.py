"""The App · Log switch at the top of every page, and the morning-check line on the Today tab."""
from __future__ import annotations

from datetime import date

import streamlit as st

# Two plain pills in one row, so nothing hides behind the closed side menu.
NAV_CSS = ("<style>.st-key-navrow{gap:.35rem}.st-key-navrow [data-testid=stPageLink] a{border:1px solid rgba(236,234,228,.16);"
           "border-radius:999px;padding:.1rem .9rem;min-height:2rem}"
           ".st-key-navrow [data-testid=stPageLink] a[disabled]{background:var(--chalk);border-color:var(--chalk);opacity:1}"
           ".st-key-navrow [data-testid=stPageLink] a[disabled] *{color:var(--bg)!important;font-weight:600;opacity:1}</style>")
LOG_TABS = ["Morning", "Pain", "Rehab", "Experiments"]
LOG_TAB_LABELS = {"Morning": ":material/wb_twilight: Morning", "Pain": ":material/healing: Pain",
                  "Rehab": ":material/self_improvement: Rehab", "Experiments": ":material/science: Experiments"}


def render_nav(current: str) -> None:
    """`current` is "App" or "Log"."""
    st.markdown(NAV_CSS, unsafe_allow_html=True)
    with st.container(horizontal=True, gap="xsmall", key="navrow"):
        st.page_link("app.py", label="App", disabled=current == "App")
        st.page_link("pages/Log.py", label="Log", disabled=current == "Log")


def open_log(tab: str) -> None:
    """Button callback: open the Log page on one of its tabs."""
    st.session_state["_log_tab"] = tab
    st.switch_page("pages/Log.py")


def morning_line(today: date, morning: list[dict]) -> tuple[str, str, bool]:
    """(icon, sentence, done) for today's morning check. Pure, so it can be tested."""
    mine = [e for e in morning if e.get("date") == today.isoformat()]
    if mine:
        e = mine[-1]
        return ("done", f"Morning check done: soreness {e['soreness']}/10, slept {e['hours_slept']:g} h, "
                      f"tiredness {e['tiredness']}/10.", True)
    return ("todo", "Morning check not logged yet today (30 seconds).", False)
