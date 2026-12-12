# How this project works (plain-English guide)

## What the app does

**HR ↔ Pace Lab** is a small website for one runner (Ian) who trains in Singapore's heat. It answers one question:

> "If I want to run with my heart rate at a certain level, how fast should I go — and how fast will my heart beat if I run at a certain speed?"

You upload the file your running watch produces after a run. The app studies how your heart rate rises as you run faster, learns *your* personal pattern, and then gives you:

- A **pace planner** (type a target heart rate, get a pace; or type a pace, get the expected heart rate).
- **Charts** showing your heart-rate curve, your fitness trend over time, and a breakdown of each run.
- A measurement of your **"heat cost"**: how many extra heartbeats per minute each degree of humidity/dew point adds.
- A **calibration** tool for a planned "step test" (running 5-minute blocks at fixed speeds).
- A **Coach** tab that writes a ready-made message you can paste into an AI chatbot (Claude, ChatGPT, etc.) for training advice.

The app is built with **Streamlit** (a tool that turns a Python script into a web page), so everything you see is produced by one Python file.

The same file also holds a **training dashboard** for lifting and running (see below).

---

## What each file is for

| File / folder | What it is |
|---|---|
| `app.py` | **The whole app** (~3,600 lines). Reads run files, cleans the data, does the maths, draws the charts, builds every tab and the dashboard. Everything below is described in terms of this file. |
| `tests/` | Automatic checks of the calculations, imports and duplicate handling, using made-up data. Run them with `python -m unittest discover -s tests`. |
| `my-data/` | Personal Strava and Hevy exports copied onto this computer. Private. |
| `my-data.db` | The dashboard's own history of runs and lifting sets. Git ignores it. A hosted copy restores it from `history/` on the `data` branch, or from `seed/` (see README.md). |
| `requirements.txt` | A shopping list of helper libraries the app needs (Streamlit for the web page, Plotly for charts, pandas/numpy/scipy for number crunching, fitdecode for reading `.fit` files, requests for talking to the internet). |
| `.streamlit/config.toml` | Look-and-feel settings: dark theme, colours, and the 60 MB upload limit. |
| `.github/workflows/keep-alive.yml` | A robot on GitHub that opens the live app every 8 hours so the free hosting doesn't put it to sleep. If it is asleep, the robot clicks the "wake up" button. |
| `data/` | Where each runner's information is stored (see below). |
| `data/ian/` | Your folder. |
| `data/<runner>/runs/*.parquet` | **One file per uploaded run**, holding every second-by-second reading (heart rate, speed, GPS, etc.). "Parquet" is just a compact table format. |
| `data/<runner>/runs_meta.json` | A **summary list** of the runner's runs: date, distance, duration, average/max heart rate, weather, indoor/outdoor. Think of it as the index card for each run. |
| `data/<runner>/user_settings.json` | The runner's personal settings (max heart rate, resting heart rate, how quickly old runs fade, etc.). |
| `data/<runner>/calibration.json` | The saved step-test stages (speed and settled heart rate). Ian has four, from 7 Dec 2026. |
| `data/trackpoints.parquet`, `data/runs_meta.json` | **Old-format leftovers** from an earlier version of the app that kept all runs in one big file. On start-up the app converts such files into the one-file-per-run format. |

---

## How an uploaded run file becomes charts

Imagine handing the app a `.fit`, `.tcx` or `.gpx` file from your watch. Here is the journey, step by step.

### 1. Upload
In the **"Add runs"** box at the top you choose one or more files. There is a tick-box to fetch weather for outdoor runs (on by default).

### 2. Reading the file (parsing)
Watch files are just long logs: every second or so the watch wrote down a time, heart rate, speed, GPS position, altitude, cadence (steps per minute), and sometimes power. The app opens the file (`.fit` is a binary format; `.tcx` and `.gpx` are text/XML) and turns it into a simple table with one row per reading.

It then tidies that table:
- Puts everything on one clock and sorts it.
- Works out distance and speed if the watch didn't record them well (using GPS positions, or repairing known unit bugs from some devices).
- Fixes cadence if the watch recorded only one foot.
- Decides if the run was **indoor** (no GPS = treadmill) or **outdoor**.
- Gives the run a unique ID built from its start time and a "fingerprint" of the file.
- Creates the summary card (distance, time, average and max heart rate, climb).

### 3. Duplicate and sanity checks
If the same run is already stored — identical file, or the same run exported twice (starts within 90 seconds, similar length) — it is skipped and you are told. Files that aren't runs, or are broken, produce a clear error message instead of crashing.

### 4. Weather (outdoor runs only)
Using the run's GPS start point and time, the app asks **Open-Meteo** (a free weather service, no account needed) for the temperature, humidity and **dew point** during the run. Dew point is the best simple measure of how muggy it felt.

### 5. Saving
The run is written to `data/<runner>/runs/<id>.parquet`, and its summary card is added to `runs_meta.json`. If GitHub saving is switched on (through secret settings), the same files are also uploaded to GitHub in one single "commit", so data survives when the free host restarts. If not, it stays on that device only (the app shows a small amber "On-device only" or green "GitHub sync" dot).

### 6. Cleaning the signal (the "Crunching runs…" step)
Raw watch data is messy, so for every run the app keeps only trustworthy moments:
- **Heart-rate spikes removed** (e.g. wrist sensor briefly reading your footsteps).
- **Cardiac lag corrected**: your heart takes ~25 seconds to catch up with a change in effort, so the heart rate is shifted back in time to line up with the effort that caused it.
- **First 90 seconds ignored** (warm-up).
- **Bad moments dropped**: GPS speed dropouts, walking/stopping (too slow, or cadence too low), impossibly fast speeds, and **hills** steeper than 5% (hills change heart rate for reasons other than speed).
- **Grouped into 15-second blocks** and averaged, then only "steady" blocks are kept (no sudden surges).

The result is a tidy list of points: "at this speed, my heart rate was this".

### 7. Learning your heart-rate curve (the model)
This is the clever part. The app draws the best straight-line relationship between speed and heart rate — but in a smart way:
- The **slope** (how many extra beats per minute each extra km/h costs you) is learned only from speed changes *inside* each run. That way, a hot or tired day doesn't get mistaken for "being less fit".
- Each run gets its **own starting level**. Heat, bad sleep or fatigue just shift that level up or down.
- **Recent runs count more** than old ones (importance halves every 21 days by default).
- If the data is too thin or odd, the slope falls back to a typical value (10 beats per km/h).
- It also works out a "typical day range" band, and a **heat cost** (beats per °C of dew point) when there are enough outdoor runs with weather data.

### 8. Drawing the charts
Using Plotly, the app then draws:

| Tab | What you see |
|---|---|
| **Plan** | The calculator. Choose outdoor/indoor and "my runs" or "calibration" as the data source, set expected dew point, then convert heart rate ↔ pace. Also shows training-zone paces. |
| **Insights → HR curve** | A scatter of all your clean 15-second points (brighter = more recent), your fitted "current fitness" line, a shaded typical-day range, optional calibration line, and heart-rate zone lines. |
| **Insights → Fitness** | One dot per run showing the pace you'd hold at an easy heart rate; a trend line shows whether you're getting faster. Plus a heat-cost chart (dew point vs. heart-rate baseline) and a sentence like "your last 3 runs project 8 s/km faster". |
| **Insights → Run detail** | Pick one run: distance, time, average pace and heart rate, weather, a chart of heart rate and pace over time against "expected" heart rate, a **map** coloured by heart rate (outdoor only), and a table of per-kilometre splits. |
| **Calibrate** | Instructions for a 25-minute step test, extraction of the steady stages from an uploaded run, and a chart of indoor vs. outdoor lines, whose gap is your measured heat cost. |
| **Coach** | Pick a run, goal and how hard it felt; the app builds one long text containing your numbers and a small chart, ready to copy into an AI chatbot or download as a `.md` file. |
| **Data** | Edit settings (max/resting heart rate, fitness memory, advanced signal options via the "Engineer" toggle), see and delete stored runs, re-fetch missing weather, and back up/restore data. |

---

## The training dashboard

Start the app, then add `/?view=dashboard` to the address. It is built for one person's data and has no runner switch.

**Adding data:** open **Add new data** and upload a Hevy export (`.csv`) or a Strava export (`.zip`). Runs and workouts already stored are not added twice; a re-uploaded Hevy workout replaces the stored copy. A workout deleted in Hevy stays in the dashboard.

| Page | What you see |
|---|---|
| **Lifts** | Each exercise's estimated one-rep max over time, and per muscle group the weekly sets and a strength trend. |
| **Runs** | Totals, any single run (time, pace, heart rate, drift, cadence fade) and the latest 20 runs. |
| **Weeks** | "What to do next" pointers, weekly distance, long run and lifting sets. |
| **Weekly report** | One finished week against the 4 weeks before (1RM against 8), with that week's logs and experiments. Fixed sentences around figures the app calculates; no AI. Can be downloaded. |
| **Compare** | Two blocks of weeks or sessions side by side, with how sure we can be about the difference. |
| **Data problems** | Unreadable or odd runs, exercises without a muscle group, and big jumps in lifting strength. |

### How the numbers are worked out

| Number | Rule |
|---|---|
| Estimated one-rep max | Weight × (1 + reps ÷ 30), for sets of 12 reps or fewer. Warm-ups left out. Body weight not included. |
| Weekly sets per muscle | Main muscle counts 1, helper muscle ½. Warm-ups and conditioning left out. The exercise-to-muscle list is in `app.py`. |
| Strength trend | Each exercise compared with its own usual level (100), middle figure per month. |
| Weekly distance and long run | Weeks start on Monday, Singapore time. Walks left out. Long run is compared with the best of the previous 4 weeks. |
| Heart-rate drift | Speed per heartbeat, first half against second half. |
| Cadence fade | Steps per minute lost from first half to second; readings below 140 left out. |
| Drift and cadence fade, both | Skip the first 5 minutes and walking pace; need 15 minutes of running left. |
| What to do next | Last 7 days against the 4 weeks before. Flags a long run over 10% up, distance over 30% up, or a muscle under half its usual sets. Rules of thumb only. |

---

## The daily logs

Open the menu with **»** at the top left. If GitHub saving is switched on, entries are copied to the `data` branch; otherwise they stay on this computer.

| Page | What you record | File |
|---|---|---|
| **Morning check** | Soreness 0–10, hours slept, tiredness 0–10. One entry per day. | `data/ian/morning_log.json` |
| **Pain log** | After a run: pain 0–10, where, from which kilometre, shoes, gone next morning. | `data/ian/pain_log.json` |
| **Rehab log** | Exercise, sets, reps, weight, notes. | `data/ian/rehab_log.json` |

The pages are in `pages/`, and the code they share is in `log_common.py`.

---

## Other things worth knowing

- **One user**: the app is for one person; there is no runner switch.
- **Optional lock screen**: a passcode can be set through secrets.
- **Timezone**: run dates use Singapore time, so a 6:30 am run isn't filed under "yesterday".
- **Heart-rate zones** are calculated from max and resting heart rate (Zone 2 = easy aerobic running, etc.).
- **Current data**: Ian has 5 runs (20 Nov – 7 Dec 2026) and a 4-stage treadmill calibration.
- **Dashboard history** (as of 11 Dec 2026): 175 runs from Strava and 85 Hevy workouts. 11 Strava runs have no recorded points and could not be read.

## Caveat

The description of the running app comes from reading the start of `app.py` closely and skimming the rest (the planner, calibration extraction, AI-prompt builder and some of the Data tab), so fine details of those parts may be more involved than described.
