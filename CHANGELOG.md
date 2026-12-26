# Changelog

What changed in the app, newest first, in plain English. Add a line here with every change.

## 27 Dec 2026 (overnight: shorter Coach answers)
**Changed**
- **Coach**: the prompt now asks for one next run first (what, which day, how long, pace or heart rate, when to stop), then up to 3 short reasons, in 120 words at most. Ask "tell me more" in the chat if you want detail.
- **Coach**: the prompt now contains your next 3 planned runs with their pace and heart rate, which planned runs have no run recorded, and a pain limit worked out from your Pain log: rest, easy only, or fine. 6/10 or more, or 4/10 or more that lasts to the next morning, means rest and see your physio or a doctor.
- **Coach**: the prompt is less than half its old length for a normal week. Left out: the minute-by-minute table for steady runs, every old morning check and rehab entry, each lifting set, estimated 1RMs, heart-rate formulas, and the questions about calibration and experiments. For the readings in detail, use Detail under More options.
- **Coach**: the goal is filled in from your race plan. "How hard it felt" starts empty instead of at 6, so the prompt never claims a number you didn't give. Environment and Detail moved under More options. Goal, effort and notes no longer carry over to another run.

## 26 Dec 2026 (treadmill speed)
**Changed**
- The heart-rate and pace model now learns from the treadmill speed you typed in Coach for a run, not the watch's speed. This can move your indoor pace predictions. Setting the speed back to 0 undoes it.

**Fixed**
- **Coach**: the treadmill speed you type in is now saved with that run when you press Generate prompt. Its distance is then used in the run list, weekly totals, longest run, Today's pointers and the pain chart, not only in part of the prompt. The watch's own figure is kept, so setting the speed back to 0 undoes it.
- **Coach**: a treadmill speed typed for one run no longer carries over to the next run you pick.

## 26 Dec 2026 (overnight review)
**New**
- **Today**: a "Today's run" card at the top shows the run your race plan has for today, with its pace and heart-rate range.
- Treadmill and outdoor pieces recorded within 20 minutes of each other now count as one run in Today's pointers, the weekly chart, the run list and the Coach prompt, so a mixed long run shows its full distance. Tap the run to see each part. Heat and pace still use every part on its own.
- **Coach**: the workout list also shows a mixed run once, with a picker for its parts. The prompt says which part it covers and describes the whole run, instead of listing the other parts as separate runs.

**Changed**
- **Today**: the morning check button now sits right under its reminder, instead of at the bottom of the page.
- **Log**: soreness and tiredness are now numbers you tap, 0 to 10. Nothing is chosen for you and both are needed, so "0 sore, 0 tired" can't be saved by accident. A new day starts blank, and picking an earlier date shows what you saved for it.
- The four small labels (sync, name, runs, cal stages) moved from the top of every tab to **More**.


## 25 Dec 2026 (overnight review)
**Fixed**
- If GitHub could only be read partly when the app started, adding a run could erase the missing runs from your list for good. The app now warns you, keeps every run in the list, uploads nothing over GitHub's copy, and fetches the missing runs next time. The same protection covers calibration and settings.
- Adding a run on your laptop no longer removes a run you added on the hosted app at the same time. Both stay.
- A run that could not be copied to GitHub is now sent the next time the app starts, or when you press "Re-pull from GitHub". Before, uploading it again was skipped as a duplicate, and "Re-pull" deleted it.
- A change to a run (such as its name) made while GitHub could not be reached is now sent later. Before, the next save undid it.
- A Hevy file that is cut off at the end is now refused. Before, half a row could replace a good set with a wrong weight.
- Watch files that write some times with fractions of a second no longer lose half their readings.
- **Log**: after saving in Pain, Rehab or Experiments, the page is meant to stay on that tab instead of jumping to Morning.
- **Log**: the date you see is the date saved, even if midnight passes before you press Save.
- **Pain**: if you type a place or kilometre but leave the slider at 0, the app now asks you to fix it. Before, it threw away what you typed.
- **Rehab**: the exercise picker no longer changes to another exercise after you save.
- **Today**: during the race plan, the long-run pointer no longer says "build back" or "keep the next one the same", which contradicted the easier weeks and the taper. In race week it names the race day.
- **Today**: "Your newest data is from ..." is now visible, not folded away. If the morning log can't be read, Today says so instead of saying you haven't logged.
- **Calibrate**: a new row before 8am no longer gets yesterday's date.

**Changed (more honest numbers)**
- "Pain and distance" needs 8 weeks instead of 6, and only claims a link when chance is an unlikely explanation.
- **Plan**: the "about 2 days in 3" range was too narrow with few runs or one test day. In made-up tests it held only 57% of the time. It is now wider and holds about 2 in 3.
- **Plan**: with 1 or 2 runs the label is "Early estimate". If you never did a calibration test outdoors, the outdoor label is "No outdoor test yet", not "Good calibration".
- The fitness trend shows its likely range, not just one number.
- "Heart rate from pace" now warns when the pace is beyond your data, as "Pace from heart rate" already did.
- Directions that named places that no longer exist now point to More.
- If the list of runs is damaged, the app now says so and changes nothing. Before, adding a run replaced the whole list.

## 18 Dec 2026 (cleanup)
**Fixed**
- After uploading watch files, the app now warns you if the runs could not be copied to GitHub (they would be lost on a restart). Before, it showed a plain "Added" message.
**Faster**
- The backup zip is only built when you press "Prepare backup", not on every tap anywhere in the app.
- The app reads its history tables once and remembers them until you import something new.

## 17 Dec 2026 (new look)
**Changed**
- New look across the app: a pulse-line logo, small status chips under the title, and calmer section headings with a thin line.
- The bottom tab bar now has an icon above each name (Today, Plan, Race, Training, Coach, More; and the four Log tabs), with a short marker for the open tab.
- **Today**: the morning check is a small status card, and "What to do next" shows one row per pointer with a coloured tag (Running, Lifting, Pain, Plan). Pointers that are only waiting for more data are tucked into a "Waiting on data" fold.
- Long grey explanations under charts and forms now sit behind a small "How this works" info button. Short one-line hints stay visible.
- Red/amber/green/blue message boxes match the app's colours instead of Streamlit's loud defaults.
- Emoji removed from run labels (now "Indoor" / "Outdoor") and from the run stats.
- Very small text (race bars and labels) made larger so it is easier to read.

## 17 Dec 2026 (streamlining)
**Notes**
- Added a rule to `CLAUDE.md`: leave the keep-alive workflow alone unless the owner says otherwise.

**Changed**
- The app now has just two places, **App** and **Log**, switched with two buttons at the top. The old six-button row and the Today card are gone.
- App has six tabs: **Today** (morning check, "What to do next", this week's race sessions, buttons to the logs), **Plan**, **Race**, **Training**, **Coach** and **More**.
- **Training** holds the Calendar, Lifts, one weekly distance and long-run chart, and one list of all your runs. Tap a row to see that run's chart, map and splits. The old separate run viewers are merged into this one.
- **More** holds one "Add data" box (watch files, Hevy .csv and Strava .zip all go in the same box), Settings with the advanced options folded away, Stored runs, Backup, Calibrate and Data problems. Runs that couldn't be read are listed only there.
- **Log** is one page with four tabs: Morning, Pain, Rehab and Experiments.
- Coach shows one new sentence about your fitness trend.
- The old `?view=dashboard` link now opens the Training tab.
- Heat cost now appears only on the Plan tab, and the race plan only on the Race tab (Today shows just this week's sessions).

**Removed**
- The Compare tab, the Weekly report, the HR curve and Fitness charts, the cadence chart, the week-by-week table, the lifting-sets chart, the Engineer switch (with its equation box, Slope number and Clean bins download) and the Sun mode switch. The maths behind Compare, the heart-rate curve and the fitness trend is still there and still tested.

**Fixed**
- The dashboard's "What to do next" and the Coach counted unreadable Strava runs differently. Both now count the same way.

**Behind the scenes**
- Removed unused code, leftovers from when the app had several runners and workarounds for older Streamlit versions. The 1RM "best per exercise" and experiment end-date calculations each now live in one place.
- Your data, settings and saved values are untouched.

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
