# Changelog

What changed in the app, newest first, in plain English. Add a line here with every change.

## 17 Dec 2026
**New**
- Dashboard: a Calendar tab. Gym days get a dumbbell, run days a running figure, with monthly totals and Prev/Next month buttons.

**Fixed**
- Calendar icons could fill the whole screen on the hosted app. The calendar now carries its own styling.

## 16 Dec 2026
**Fixed**
- Keep-alive robot (stops the hosted app falling asleep): now runs every 4 hours, keeps looking for the wake button, re-arms its schedule, and reports a failure if the sleep screen is still showing.

## 15 Dec 2026
**New**
- Lifting: exercises without a muscle group now show under "Unmapped" instead of disappearing.
- Added Hack Squat, Iso-Lateral High Row, Preacher Curl and Pullover machines to the muscle list.

## 14 Dec 2026
**New**
- Keep-alive robot that visits the hosted app so it doesn't sleep.

**Fixed**
- Hevy exports with the newer date style (e.g. "Dec 13, 2026, 5:35 PM") now import.

## 13 Dec 2026
**New**
- "What to do next" pointers now use pain, sleep and the race plan, and are saved so you can review later whether they helped.
- Uncertainty ranges on the fitness trend, heat cost and pace planner.
- Heart-rate drift explained in words, with a warning when pace wasn't steady.
- A navigation row at the top and a Today card.
- Notes when the pace model is built on old runs, and how rough one-rep-max estimates are.
- Sun mode for reading outdoors in glare.
- Race plan: calibration stages at 8.5 to 11.5 km/h; longer long runs in weeks 1–4.

**Improved for phones**
- Bigger touch inputs, readable greyed-out buttons, a swipeable one-row navigation bar, cleaner zone cards, the 14-week race table tucked into a fold-out, a smaller Today card and a tidier settings form.
- Sun mode and the navigation buttons no longer reload the whole page.

## 12 Dec 2026
**New**
- First version of the app, with your training history.
- Race tab with the half-marathon plan (week 1 threshold marked done); calibration tests in weeks 4, 8 and 13 replace that week's Tuesday threshold run.
- Typing a speed instead of a pace.
- Coach data: 10-second blocks.

**Fixed**
- Phone tab bar no longer sits under Streamlit's "Manage app" button.
- Saved runs can't vanish after the hosted app restarts: it re-checks GitHub on start and whenever the run list changes.
- Misaligned pace boxes.
- Coach data no longer drops blocks shorter than 15 seconds.

**Removed**
- The optional passcode lock screen.
- The race tab's "no stopping" box.
