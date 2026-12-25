"""Log: the morning check, after-run pain, rehab exercises and experiments, one tab each."""
from __future__ import annotations

import streamlit as st

from log_common import start_page
from log_tabs import experiments, morning, pain, rehab
from nav import LOG_TAB_LABELS, LOG_TABS

start_page("Log", ":material/edit_note:")
want = st.session_state.get("_log_tab")  # kept, because a changed default resets the tabs
tabs = st.tabs([LOG_TAB_LABELS[t] for t in LOG_TABS], default=LOG_TAB_LABELS.get(want))
for tab, page in zip(tabs, (morning, pain, rehab, experiments)):
    with tab:
        page.main()
