"""Log: the morning check, after-run pain, rehab exercises and experiments, one tab each."""
from __future__ import annotations

import streamlit as st

from log_common import start_page
from log_tabs import experiments, morning, pain, rehab
from nav import LOG_TABS

start_page("Log", "📝")
tabs = st.tabs(LOG_TABS, default=st.session_state.pop("_log_tab", None))
for tab, page in zip(tabs, (morning, pain, rehab, experiments)):
    with tab:
        page.main()
