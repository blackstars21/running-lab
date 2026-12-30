# 10: Real data on the laptop (ASK FIRST)

**What to build:** ASK THE USER BEFORE STARTING. A small server holds the GitHub token and reads and saves the same data branch the Streamlit app uses, so both apps work side by side. The user types the token in; it is never read by the agent or put in the page. Saving and deleting need a passcode, so a stranger cannot erase history; viewing stays open (the user said privacy of this data does not matter to them).

**Blocked by:** 05 (Today tab), 07 (Watch uploads, calibration and settings), 08 (Strava and Hevy imports), 09 (Coach prompt)

**Status:** done

- [x] The user approved this step
- [x] Saving from either app keeps the other's changes
- [x] Key numbers match the Streamlit app on real data
- [x] Saving without the passcode is refused
- [x] Real data files are not edited or deleted without asking
- [x] Before real data: clear the made-up pointers (and made-up log entries) the page saved in the browser during tickets 1 to 9

## Notes (2026-12-30)

- Built: `web/real.py`, `web/serve.py`, `web/mode.js`, the real-data half of `web/store.js`, `follow_github` in `app.py`, `tests/test_web_real.py`.
- Real data, read-only: Today, Plan paces, Training totals and the coach prompt (identical text) match the Streamlit app.
- Saving, on a branch `data-test` copied from `data` (deleted afterwards; `data` stayed at 7177d47): from the page's buttons, a run, a Hevy workout, settings, a calibration stage, a run delete and a pain entry; wrong passcode refused by the server test. The Streamlit app's saving code then saved to the same branch, and neither side lost the other's changes.
- Made-up log entries in the browser are cleared on the first load with real data (checked in the built-in browser).
- Not checked: the running Streamlit app against GitHub (its code was called directly), a Strava zip with real data, a phone, the user's own browser, the user's own passcode.
