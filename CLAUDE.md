# HR ↔ Pace Lab

Streamlit app that learns the owner's heart-rate vs pace relationship from watch files (.fit/.tcx/.gpx) and plans paces for Singapore heat.

It also has a training dashboard (lifting and running) at `?view=dashboard`.

## Layout
- `app.py` holds the main app, dashboard included. The daily logs are separate pages in `pages/`, sharing `log_common.py`.
- The app is for one person only.
- `tests/` holds the tests. They use made-up data, never the real exports or `data/`.
- `data/<runner>/` holds real personal run data. Never edit, delete or regenerate it without asking.
- `my-data/` holds personal Strava and Hevy exports. Treat it as private and never edit or delete it without asking. It is currently tracked by Git on the `claude-practice` branch, so don't merge those files into `main`.
- `my-data.db` is the dashboard's local history. Git ignores it; never commit it.

## Run
- Install: `pip install -r requirements.txt`
- Start: `python -m streamlit run app.py` (add `/?view=dashboard` to the address for the dashboard)
- Test: `python -m unittest discover -s tests`

## Conventions
- Pace is shown as min/km, speed as km/h. Dates use Singapore time (Asia/Singapore).
- Run files are immutable: one parquet per run, with a summary in `runs_meta.json`.
- Optional secrets (GitHub sync) go in Streamlit secrets, never in code.

## Hosting
- The hosted copy is the private `running-lab` repo (see README.md). Its `seed/history.db.gz` is private training history, so that repo must never be made public, and `seed/` never goes into any other repo.
- The hosted app saves to the `data` branch.
- Explain changes in plain English; the owner is not a programmer.
- Add a plain-English line to `CHANGELOG.md` with every change.
