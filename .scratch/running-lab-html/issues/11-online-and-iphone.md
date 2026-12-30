# 11: Online and iPhone test (ASK FIRST)

**What to build:** ASK THE USER BEFORE STARTING. Publish to its own Cloudflare address (free plan) and test on the user's iPhone. The Streamlit app and its keep-alive workflow stay as they are; retiring them is a separate decision.

**Blocked by:** 10 (Real data on the laptop (ASK FIRST))

**Status:** published; bottom bar checked on the iPhone, rest of the checklist not confirmed

- [x] The user approved publishing and the wrangler commands
- [x] The user typed the secrets in
- [ ] Every tab works on the iPhone

## Notes (2026-12-30)

- Built: `online/` (worker, wrangler config, build step, pretend GitHub, tests), `tests/test_web_online.py`, the online half of `web/store.js`.
- Checked locally on made-up data: every save without the right passcode is refused and writes nothing; in the built-in browser a run was added and deleted and the history saved.
- Published with the user's yes: https://running-lab.scratch-2026-12-22-6a461e.workers.dev. Only the page files were uploaded.
- Checked online: real data loads on every tab (built-in browser, no console errors); all eight save routes refuse no passcode and a wrong one; other files (server code, secrets, trackpoints) are not served.
- Not checked: a save from the online page with the real passcode, and the iPhone.

iPhone checklist (Safari, the address above):
1. Each tab opens and shows your data: Today, Plan, Race, Training, Coach, More; Log: Morning, Pain, Rehab, Experiments.
2. Coach: Copy prompt, then paste it somewhere.
3. Log one morning check (asks for the passcode), reload, and it is still there.
4. More > Add data: pick a watch file or export from the phone.

- 2026-12-30: the user confirmed the flush bottom bar works from the Home Screen.
- The newer `app.py` was published on 2026-12-30, so the online Streamlit app re-reads what the page saves. (A reboot of the older app was not enough.)
