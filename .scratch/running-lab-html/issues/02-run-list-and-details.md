# 02: Run list and run details

**What to build:** The Training tab lists runs and opens one with its charts, reading made-up data in the same file formats the app saves today, including the per-run parquet files and the run index. This is the early test of whether a browser can read the saved files.

**Blocked by:** 01 (Page shell and Race tab)

**Status:** done

- [x] Made-up parquet runs are read in the browser
- [x] Totals, pace and mixed-run grouping match Python on the same data
- [x] If the format cannot be read, stop and report before going on
