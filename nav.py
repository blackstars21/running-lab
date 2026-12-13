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
PAGE_FILES = [("Morning", "pages/Morning_check.py"), ("Pain", "pages/Pain_log.py"),
              ("Rehab", "pages/Rehab_log.py"), ("Experiments", "pages/Experiments.py")]
PAGE_ADDRESS = dict(LINKS)
NAV_CSS = "<style>.st-key-navrow{gap:.35rem;flex-wrap:nowrap!important;overflow-x:auto;scrollbar-width:none;-webkit-mask-image:linear-gradient(90deg,#000 92%,transparent);mask-image:linear-gradient(90deg,#000 92%,transparent);padding-right:1.2rem}.st-key-navrow>*{flex:0 0 auto}.st-key-navrow [data-testid=stPageLink] a{border:1px solid rgba(250,250,250,.2);border-radius:999px;padding:.1rem .7rem;min-height:2rem}.st-key-navrow [data-testid=stBaseButton-secondary],.st-key-navrow [data-testid=stBaseButton-primary]{border-radius:999px;padding:.1rem .7rem;min-height:2rem}.st-key-navrow [data-testid=stPageLink] a[disabled]{background:#ECEAE4;border-color:#ECEAE4;opacity:1}.st-key-navrow [data-testid=stPageLink] a[disabled] *{color:#0F1316!important;font-weight:600;opacity:1}</style>"
_OLD_NAV_CSS = ("<style>.navrow{display:flex;flex-wrap:wrap;gap:.35rem .5rem;margin:.2rem 0 .8rem}"
           ".navrow a,.navrow b{padding:.2rem .65rem;border-radius:999px;font-size:.85rem;text-decoration:none;"
           "border:1px solid #2a3238;color:inherit}.navrow b{background:#ECEAE4;color:#0F1316;border-color:#ECEAE4}</style>")


def _go_app(view: str | None) -> None:
    """Button callback: open the home page or the dashboard without reloading the browser page."""
    if not st.session_state.get("_on_main_app"):
        st.session_state["_open_view"] = view  # switch_page drops the address options, so carry the choice here
        st.switch_page("app.py")
    elif view:
        st.query_params["view"] = view
    elif "view" in st.query_params:
        del st.query_params["view"]


def _nav_button(label: str, view: str | None, current: str, key: str) -> None:
    st.button(label, key=key, type="primary" if label == current else "secondary",
              disabled=label == current, on_click=_go_app, args=(view,))


def render_nav(current: str) -> None:
    """A row of buttons to every part of the app, so nothing hides behind the closed side menu.
    Uses Streamlit's own navigation (no full browser reload, unlike plain links)."""
    current = PAGE_TITLES.get(current, current)
    st.session_state["_on_main_app"] = current in ("Home", "Dashboard")
    st.markdown(NAV_CSS, unsafe_allow_html=True)
    with st.container(horizontal=True, gap="xsmall", key="navrow"):
        _nav_button("Home", None, current, "nav_home")
        _nav_button("Dashboard", "dashboard", current, "nav_dash")
        for label, path in PAGE_FILES:
            st.page_link(path, label=label, disabled=label == current)
    # Bring the current page's pill into view when the row is wider than the screen.
    st.html("<script>let n=0;const t=setInterval(()=>{const e=document.querySelector('.st-key-navrow a[disabled], .st-key-navrow button:disabled');"
            "const r=e&&e.closest('.st-key-navrow');if(r&&r.scrollWidth>r.clientWidth){r.scrollLeft=Math.max(0,e.getBoundingClientRect().right-r.getBoundingClientRect().right+r.scrollLeft+40);}"
            "if(++n>8)clearInterval(t);},150);</script>", unsafe_allow_javascript=True)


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


TODAY_CSS = ("<style>.st-key-today [data-testid=stMarkdownContainer] p{font-size:.9rem}"
             ".st-key-today_actions{flex-wrap:wrap}"
             ".st-key-today_actions [data-testid=stPageLink] a{border:1px solid rgba(236,234,228,.22);border-radius:10px;"
             "min-height:2.5rem;padding:.3rem .9rem;justify-content:center}"
             ".st-key-today_actions button{min-height:2.5rem}</style>")


def render_today(today: date, meta: list[dict], morning: list[dict]) -> None:
    st.markdown(TODAY_CSS, unsafe_allow_html=True)
    with st.container(border=True, key="today"):
        st.markdown("**Today**")
        pages = []
        for icon, text, page in today_lines(today, meta, morning):
            st.markdown(f"{icon} {text}")
            if page:
                pages.append(page)
        with st.container(horizontal=True, key="today_actions"):
            for page in pages:
                st.page_link(dict(PAGE_FILES)[page], label=f"Open {page.lower()} check" if page == "Morning" else f"Open {page.lower()}")
            st.button("Open the dashboard", key="today_dash", on_click=_go_app, args=("dashboard",),
                      help="What to do next, the weekly report and lifting.")
