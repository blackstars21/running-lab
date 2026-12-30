# HR ↔ Pace Lab

Streamlit app that learns the owner's heart-rate vs pace relationship from watch files (.fit/.tcx/.gpx) and plans paces for Singapore heat.

It also covers training (lifting and running) in the Training tab. The old `?view=dashboard` link opens it.

## Layout
- `app.py` holds the whole App (six tabs: Today, Plan, Race, Training, Coach, More). The Log is one page, `pages/Log.py`, with four tabs whose code is in `log_tabs/`, sharing `log_common.py`. `nav.py` has the App · Log switch.
- The app is for one person only.
- `web/` is a plain HTML version built beside the Streamlit app (tickets in `.scratch/running-lab-html/issues`). Open it with `web/Open Running Lab.bat`. With a token in `~/running-lab-secrets.env` (never open or print it) it reads and saves the real `data` branch through `web/real.py`, which runs `app.py`'s own saving code in `~/running-lab-local`; without one it uses made-up data and saves only in the browser. Use `--read-only` when checking against real data, and `RUNNING_LAB_BRANCH` for a test branch. `app.follow_github` makes each app pick up the other's saves. Where it copies the app's sums, `tests/test_web_*.py` compare the two, so change both together.
- `online/` is the Cloudflare server for `web/`: `worker.js` is `web/real.py` and `app.py`'s saving rules in JavaScript, so change them together (`tests/test_web_online.py` compares them). `build.mjs` copies only the page files into `online/public/`. It is live at https://running-lab.scratch-2026-12-22-6a461e.workers.dev. Publish or change it only when the owner says so.
- `tests/` holds the tests. They use made-up data, never the real exports or `data/`.
- `data/<runner>/` holds real personal run data. Never edit, delete or regenerate it without asking.
- `my-data/` holds personal Strava and Hevy exports. Treat it as private and never edit or delete it without asking. It is currently tracked by Git on the `claude-practice` branch, so don't merge those files into `main`.
- `my-data.db` is the dashboard's local history. Git ignores it; never commit it.

## Run
- Install: `pip install -r requirements.txt`
- Start: `python -m streamlit run app.py` 
- Test: `python -m unittest discover -s tests`

## Conventions
- Pace is shown as min/km, speed as km/h. Dates use Singapore time (Asia/Singapore).
- Run files are immutable: one parquet per run, with a summary in `runs_meta.json`.
- Optional secrets (GitHub sync) go in Streamlit secrets, never in code.

## Hosting
- Don't touch the keep-alive workflow (`.github/workflows/keep-alive.yml`) unless the owner specifically says so. It works well as it is.
- The hosted copy is the `running-lab` repo (see README.md). Its `seed/history.db.gz` is private training history, and it is public: the owner chose on 2026-12-30 to keep it that way. Don't change its visibility, and `seed/` never goes into any other repo.
- The hosted app saves to the `data` branch.
- Explain changes in plain English; the owner is not a programmer.
- Add a plain-English line to `CHANGELOG.md` with every change.
