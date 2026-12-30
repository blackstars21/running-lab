# 07: Watch uploads, calibration and settings

**What to build:** Add .fit, .tcx and .gpx files, enter or extract calibration stages, change settings, manage stored runs and download a backup. This is the test of whether a browser can write the saved files.

**Blocked by:** 03 (Pace planner)

**Status:** done

- [x] Each file type gives the same summary as Python
- [x] Duplicates are refused
- [x] A new run file can be read by the Streamlit app
- [x] Run files already saved are never changed

## Checked (30 Dec 2026)

- Summaries and every reading match Python for made-up .fit, .tcx, .gpx and .gz files (`tests/test_web_watch.py`).
- Duplicates refused: tests, and in the browser.
- A run file written by the browser is byte-for-byte the one the tests write, and app.py reads it.
- Saved run files unchanged after adding again, adding more and the app's own saves. The page adds, never overwrites.
- Not checked: a real watch file, a real iPhone, the live weather service.
