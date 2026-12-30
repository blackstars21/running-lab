# Running Lab HTML: ticket queue

State: RUNNING (change to PAUSED when the user says "pause"; back on "resume")

Rules for the session that runs this queue:
- One ticket per new session, one at a time, model claude-sonnet-5-6, same folder, no commits.
- Before starting the next ticket: state is RUNNING, and the last ticket's work was checked.
- Do not ask after each ticket (user, 2026-12-29). Stop and tell the user only if a ticket fails, is blocked, or something has to change or be decided.
- Markdown (user, 2026-12-30): every finished ticket updates its ticket file, `CHANGELOG.md`, the web section of `README.md` and, if the layout changed, `CLAUDE.md`. Say this in every later brief and check it before starting the next.
- Ticket 9 brief: the "Raw points" crash is fixed in app.py, so put that choice back in the web page's settings.
- Look (user, 2026-12-29): Running Lab's own design (ui.py, app.py) plus the liquid glass from sg-trial/public on floating parts only. Say this in every later ticket brief.
- Glass motion (user, 2026-12-29): copy the liquid glass animations from rotate/code/public (glass.js, style.css). Say this in every later ticket brief.
- Tickets 10 and 11 start only after the user says yes to each.
- Ticket 11: the user said "Yes to 11 / Publish to a Cloudflare address anyone can view, saving behind your passcode" (2026-12-30).
- Ticket 10: the user said "Yes to 10" (2026-12-30). Start it after ticket 9 checks out. Token and passcode go in a private file outside the repository that the agent never opens. Ticket 11 still needs its own yes.

Order: 01, 02, 03, 04, 05, 06, 07, 08, 09, 10 (ask), 11 (ask)

After ticket 11 and BEFORE the audit (user, 2026-12-30): a new session does a visual check of every tab and screen (including Log, sheets, pills, open and empty states) at phone and laptop width, looks at screenshots for spacing, alignment, overlap and cut-off text, fixes what is wrong in web/ only, and updates the markdown files. Publish the fixes as the Overnight line says.
After ticket 11: run the `ponytail-audit` skill (user asked 2026-12-29). It only reports and changes nothing.
Then, last of all, put the laptop to sleep (user, 2026-12-30). First list ALL other sessions (not only linked ones). If any is still working, do not sleep: tell it to put the laptop to sleep when its work is done, after checking that no other session is still working.
- Overnight (user, 2026-12-30): "i'll sleep after 11 is done so u do the queue on auto and sleep my laptop at the end". Run visual check, then audit, then sleep, without asking. Then the user said "publish fixes auto" (2026-12-30): publish the visual fixes to the ticket 11 Cloudflare address without asking, only after tests pass, and check the live page afterwards. If a step is blocked, note it and go on to the next, and still sleep at the end.

Done: 01, 02, 03, 04, 05, 06, 07, 08, 09, 10, 11 (iPhone check is the user's, in the morning)
Running: nothing. Visual check done and published. Audit fixes 1-5 done and published on 2026-12-30 (232 tests OK). Fix 6 (remove the old Streamlit screens) waits for the user after the iPhone check. The running-lab repository is public and the user chose to keep it so (2026-12-30).
The bottom bar works on the iPhone (2026-12-30). The new page's code is committed to the branch `html-version`, not merged into `main`.
Sleep: the overnight sleep did not happen and the user is now awake, so ask before putting the laptop to sleep.
