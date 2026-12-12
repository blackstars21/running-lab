# Design notes: tracking running, lifting and rehab

Status (11 Dec 2026): partly built. The interview answers below are the original wishes; the storage plan was the first proposal.

## Where things stand

**Built**
- Importing Strava and Hevy exports without duplicates.
- Cadence fade, heart-rate drift, weekly distance and long run progress.
- Lifting: estimated one-rep max, weekly sets per muscle, strength trend per muscle group.
- A four-page dashboard and first "what to do next" pointers.
- Daily logs: morning check, after-run pain and rehab exercises. (Pain and exercise logs were added later, although the interview first left them out.)

**Not built**
- Power analysis.
- Zone 2 base compared with threshold and VO2 max.
- Hypothesis (experiment) tracker.
- Rehab range and strength tests (the rehab log records exercises, not test results).
- Links between running, lifting and rehab.
- Saving past pointers to review whether they helped.

**Different from the storage plan below:** the dashboard keeps its history in one local database file (`my-data.db`) rather than plain files in each runner's folder, and it is backed up to GitHub only when saving is switched on, as on the hosted copy.

## End goal (in the owner's words)
"End state should be that my data can be used to inform my training plans."

## Interview answers

### Running
- Keep what the app does now: pace and heart rate.
- Analyse other metrics, such as cadence and power.
- Use them to give actionable pointers for the next run.
- Compare the Zone 2 (easy aerobic) base against VO2 max and threshold, to see which part of the cardio system needs more work.

### Lifting
- Lifting is recorded in the Hevy app.
- Wants to enter a hypothesis (example: emphasise the lowering phase of a lift, or not).
- Then check its effect over time on strength, size, power, endurance, lactic acid and similar.

### Rehab
- Wants to track range and strength tests (repeatable measurements).
- Wants to link rehab to training, to see how runs and lifts affect it.
- Pain scores and exercise logs were not selected, so they are left out.

## Proposed storage plan

Keep the app's existing pattern: one folder per runner, plain files, backed up to GitHub, and every record carries a date so records can be lined up across areas.

1. **Running (extends what exists)**
   - Each run keeps its second-by-second readings (cadence and power are already in these files).
   - Each run's summary card gets extra numbers: average cadence, average power, time in each heart-rate zone.
   - A new "fitness profile" file records over time how the Zone 2 base, threshold and VO2 max compare, to show which needs work.
   - A new file stores the next-run pointers with date and reason, so their usefulness can be reviewed later.
2. **Lifting (from Hevy)**
   - Import a Hevy export (to be checked: what it contains and whether it is a spreadsheet file).
   - One record per set: date, exercise, weight, reps, notes.
   - Re-importing the same file must not create duplicates.
3. **Hypotheses (experiment tracker)**
   - One small card per hypothesis: name, start date, end date, exercises it applies to, results to watch.
   - The app compares the weeks before and after the start date and shows whether anything moved.
   - Hevy does not record lowering-phase emphasis, so the owner tags those sessions by hand.
4. **Rehab**
   - One row per test: date, test name (hop distance, calf raises, knee bend angle), side, result.
   - Allows charts over time and left vs right comparison.
5. **Links between areas**
   - Nothing extra stored. Records are joined by date when drawing charts (for example, heart rate the day after heavy leg days, or hop test results in high-mileage weeks).

Files live in each runner's existing folder next to the run files, in the same plain formats the app uses now. Running, lifting and rehab data stay in separate files.

## Limits and open questions
- Weak lifting-to-running links need many weeks of data. The app should say "not enough data yet" rather than guess.
- Power and cadence only help if the watch records them. 96 of the 175 imported runs have power readings.
- Hevy exports have sets, reps, weight and exercise names, but no muscle groups and no gym or machine. Training at different gyms makes machine weights hard to compare.
- Walk breaks leave many short runs without enough steady running for drift or cadence fade.
- Nothing backs up `my-data.db`. It can be rebuilt by uploading the Strava and Hevy exports again.

## Suggested next step
Choose between rehab tests (simple to record, and part of the original goal) and the hypothesis tracker for lifting.
