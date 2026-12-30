# 09: Coach prompt

**What to build:** The Coach tab builds the same prompt as today, ready to copy.

**Blocked by:** 03 (Pace planner), 04 (Log page), 06 (Lifts, calendar and data problems)

**Status:** done

- [x] The prompt matches Python's text on the same made-up data
- [x] Copy works on a phone (checked at phone width in a desktop browser only, **not on a real phone**)

## Notes

- Built in `web/coach.js`; compared with Python in `tests/test_web_coach.py`. All 222 tests pass.
- Copy showed "Copied ✓" both normally and with the fallback used over plain http. The clipboard contents could not be read back. Try it on the real phone once the page is online.
- "Raw points" is offered again in the new page's Settings.
- Unlike the current app, the page does not fall back to the CSV files in `my-data/`, and a changed treadmill speed is saved in the browser only.
- Not tried with real data, and the prompt was not pasted into an AI chat.
