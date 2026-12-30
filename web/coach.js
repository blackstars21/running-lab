// The Coach tab: the prompt for Claude, ChatGPT or Gemini. The words and sums are a copy of app.py's
// (build_ai_analysis_bundle, the coach_* functions and render_coach); tests/test_web_coach.py checks the
// text is the same. Change both together. Dates are "YYYY-MM-DD" strings in Singapore time.
"use strict";
(function () {
  const node = typeof module !== "undefined";
  const Race = node ? require("./race.js") : window.Race;
  const Runs = node ? require("./runs.js") : window.Runs;
  const Model = node ? require("./model.js") : window.Model;
  const Today = node ? require("./today.js") : window.Today;
  const Log = node ? require("./log.js") : window.Log;
  const { pyFixed, paceStr, hmsStr, sgDate, groupMixed } = Runs;
  const { addDays, weekStart } = Today;

  const HOW_TO_ANSWER = `## How to answer
Use only the facts above. Reply in this shape, at most 120 words in total, in plain everyday words:

**Next run:** what, which day and date, how long, and the pace or heart rate to hold.
**Stop or skip if:** one sentence with a clear limit, such as pain above 3/10 or a changed stride.
**Why:** 1 to 3 bullets, one short sentence each, each using one of my numbers.
**Watch out:** one sentence, only if something not recorded could change this advice, or a bigger risk is coming, such as a close race much longer than my longest run. Say what to do about it. Otherwise leave this line out.

End there. I will ask if I want more detail or a review of the run.

How to choose the next run:
- Pick one session, no options. Start from the first planned run above and follow my pain limit. You may make it easier or shorter, never longer, faster or harder.
- Pain limit REST: the first line is "**Next run:** none for now, rest from running", then to see my physio or a doctor, what has to be true before I run again, and to ask them about my rehab and leg lifting too. Give no workout.
- Pain limit EASY ONLY: no fast running, and nothing longer than planned.
- Sore, tired or short of sleep: easy running instead of a threshold run, and shorter than planned.
- 7 or more days without a run: one easy run of 40 minutes at most, or less if the plan says less. After an illness, add chest pain, dizziness or unusual breathlessness to the stop line, and to see a doctor if they happen.
- Missed runs are gone. Do not add them to later days.
- If my notes mention a sudden pop, swelling, limping, pain when walking, chest pain or fainting, treat it as REST and tell me to get medical help soon.
- If the run I picked has no heart rate, also say how the run should feel, such as being able to talk in full sentences.
- "Not recorded" means unknown. Say so instead of guessing. Do not name an injury or change my physio's exercises.`;

  const INTERVAL_GOALS = ["Threshold intervals (e.g. 5×1 km)", "2.4 km time trial / race", "Calibration step test"];
  const GOALS = ["Zone 2 aerobic base", "Tempo / steady state", INTERVAL_GOALS[0], INTERVAL_GOALS[1], "Long run", "Recovery / easy + strides", INTERVAL_GOALS[2]];
  const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  const num = (v) => typeof v === "number" && !Number.isNaN(v);
  const toMs = (day) => Date.parse(day + "T00:00:00Z");
  const daysBetween = (a, b) => Math.round((toMs(b) - toMs(a)) / 864e5);
  const weekday = (day) => (new Date(toMs(day)).getUTCDay() + 6) % 7; // Monday is 0
  const dayName = (day) => DAYS[new Date(toMs(day)).getUTCDay()];
  const month = (day) => MONTHS[Number(day.slice(5, 7)) - 1];
  const oneLine = (text) => (text === null || text === undefined || Number.isNaN(text) ? "" : String(text).split(/\s+/).filter(Boolean).join(" "));
  const general = (v) => String(Number(Number(v).toPrecision(6))); // Python's {:g}
  const signed = (v, places) => { const s = pyFixed(v, places); return s.startsWith("-") ? s : "+" + s; };
  const asFloat = (v) => (Number.isInteger(v) ? v.toFixed(1) : String(v)); // Python prints a float as 27.0, not 27
  const sum = (list) => list.reduce((a, b) => a + b, 0);
  const mean = (list) => { const v = list.filter(num); return v.length ? sum(v) / v.length : NaN; };
  const median = (list) => {
    const s = list.filter(num).sort((a, b) => a - b), mid = s.length >> 1;
    return !s.length ? NaN : s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
  };
  const kmhPace = (v) => paceStr(v > 0 ? 3600 / v : NaN);
  const weatherOf = (m) => (typeof m.weather === "string" ? JSON.parse(m.weather) : m.weather) || {};
  const partLabel = (m) => `${m.is_indoor ? "Treadmill" : "Outdoor"} ${pyFixed(m.distance_m / 1000, 1)} km`;

  // ---------- the run that was picked ----------
  function lagAlign(g, lag) {
    const valid = [...Array(g.n).keys()].filter((i) => num(g.hr[i]));
    if (!(lag > 0 && valid.length >= 2)) return [...g.hr];
    const xp = valid.map((i) => g.elapsed_sec[i]), fp = valid.map((i) => g.hr[i]);
    return g.elapsed_sec.map((t) => {
      const x = t + lag;
      if (!(x >= xp[0] && x <= xp[xp.length - 1])) return NaN;
      let lo = 0, hi = xp.length - 1;
      while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (xp[mid] <= x) lo = mid; else hi = mid; }
      if (x >= xp[hi]) return fp[hi];
      return fp[lo] + ((x - xp[lo]) * (fp[hi] - fp[lo])) / (xp[hi] - xp[lo]);
    });
  }

  function elevationGain(altitude) {
    const a = altitude.filter(num);
    if (a.length < 2) return 0;
    let gain = 0, ref = a[0];
    for (const v of a.slice(1)) {
      if (v - ref >= 2) { gain += v - ref; ref = v; } else if (v < ref) ref = v;
    }
    return gain;
  }

  // The "expected heart rate" line: calibration stages first, then recent runs, then a typical starting point.
  function benchmark(calPoints, clean, settings, env) {
    const fallback = Number(settings.manual_heat_offset_bpm ?? 10);
    const cal = Model.fitCalibrationModel(calPoints, env, fallback);
    if (cal) {
      return { slope: cal.coeffs[0], b0In: cal.b0_indoor, heat: cal.heat_offset_bpm, source: cal.heat_empirical ? "Measured" : "Manual fallback estimate", hasCal: true };
    }
    const rows = clean.filter((r) => r.is_indoor === (env === "Indoor"));
    const fit = rows.length >= 6 ? Model.fitHrSpeedModel(rows, 1, true, Number(settings.half_life_days)) : null;
    if (fit) {
      const [slope, b0] = fit.coeffs;
      return { slope, b0In: env === "Indoor" ? b0 : b0 - fallback, heat: fallback, source: "Manual fallback estimate", hasCal: false };
    }
    return { slope: 10, b0In: 45, heat: fallback, source: "Default prior", hasCal: false };
  }

  // app.py's build_ai_analysis_bundle. `readings` is Runs.tidy's columns. blockSec 0 picks the detail from the goal.
  function bundle({ readings, run, meta, settings, zones, calPoints, clean, env = "Auto", goal, rpe = null, notes = "", blockSec = 0, treadmill = 0, context = [] }) {
    const auto = blockSec === 0, block = blockSec || 60;
    let g = readings;
    if (treadmill > 0) g = { ...g, speed_kmh: g.speed_kmh.map(() => treadmill), distance_m: g.elapsed_sec.map((s) => (treadmill / 3.6) * s) };
    const autoIndoor = !g.lat.some(num) || !g.lon.some(num);
    const runEnv = env === "Auto" ? (autoIndoor ? "Indoor" : "Outdoor") : env;
    const bm = benchmark(calPoints, clean, settings, runEnv);
    const b0 = runEnv === "Indoor" ? bm.b0In : bm.b0In + bm.heat;
    const expected = (v) => bm.slope * v + b0;

    const lagged = lagAlign(g, Math.trunc(settings.hr_lag_sec ?? 25));
    const exp = g.speed_kmh.map((v) => (v > 2 ? expected(v) : NaN));
    const dur = g.n ? g.elapsed_sec[g.n - 1] : 0;
    const known = g.distance_m.filter(num);
    const dist = known.length ? known[known.length - 1] : 0;
    const avgV = dur > 0 && dist > 0 ? dist / 1000 / (dur / 3600) : mean(g.speed_kmh);
    const hrs = g.hr.filter(num);
    const elev = elevationGain(g.altitude_m);

    const settled = [...Array(g.n).keys()].filter((i) => g.elapsed_sec[i] >= 90 && g.speed_kmh[i] >= 6 && num(lagged[i]));
    let delta = NaN, drift = NaN, ef = NaN, h1 = NaN, h2 = NaN;
    if (settled.length >= 10) {
      const of = (list, ids) => mean(ids.map((i) => list[i]));
      const speed = of(g.speed_kmh, settled), hr = of(lagged, settled);
      delta = hr - of(exp, settled);
      ef = (speed * 1000) / 60 / hr;
      const mid = settled.length >> 1, halves = [settled.slice(0, mid), settled.slice(mid)];
      const [ef1, ef2] = halves.map((ids) => (of(g.speed_kmh, ids) * 1000) / 60 / of(lagged, ids));
      drift = ef1 > 0 ? ((ef1 - ef2) / ef1) * 100 : NaN;
      [h1, h2] = halves.map((ids) => mean(ids.map((i) => lagged[i] - exp[i])));
    }

    const zonePcts = [];
    if (hrs.length) {
      const share = (count) => Number(pyFixed((100 * count) / hrs.length, 1));
      const below = hrs.filter((v) => v < zones[0].lo_bpm).length;
      if (below) zonePcts.push(["<Z1", share(below)]);
      for (const z of zones) zonePcts.push([z.code, share(hrs.filter((v) => v >= z.lo_bpm && v <= z.hi_bpm).length)]);
    }
    const inZones = zonePcts.filter(([code]) => code.startsWith("Z"));
    const primary = inZones.length ? inZones.reduce((a, b) => (b[1] > a[1] ? b : a))[0] : "—";

    let splits = Runs.splits(g);
    if (treadmill > 0) splits = splits.map((s) => ({ ...s, pace: kmhPace(treadmill) }));

    const blocks = new Map();
    for (let i = 0; i < g.n; i++) {
      const b = Math.floor(g.elapsed_sec[i] / Math.max(block, 5));
      if (!blocks.has(b)) blocks.set(b, []);
      blocks.get(b).push(i);
    }
    const blockLines = [], chart = [];
    for (const [, ids] of [...blocks].sort((a, b) => a[0] - b[0])) {
      const t = g.elapsed_sec[ids[ids.length - 1]] / 60;
      const middle = median(ids.map((i) => g.speed_kmh[i]));
      const v = num(middle) ? middle : 0;
      const hr = mean(ids.map((i) => g.hr[i]));
      chart.push({ time_min: t, actual_hr: hr, expected_hr: v > 2 ? expected(v) : NaN, pace: v > 2 ? kmhPace(v) : "0:00" });
      blockLines.push(`${pyFixed(t, block < 60 ? 2 : 0)},${chart[chart.length - 1].pace},${num(hr) ? pyFixed(hr, 0) : ""}`);
    }

    const whole = groupMixed(meta).find((m) => (m.parts || []).some((p) => p.run_id === run.run_id));
    const wx = weatherOf(run);
    const hasWx = wx.dew_c !== null && wx.dew_c !== undefined;
    let usual;
    if (bm.source === "Default prior") usual = "not known yet, so do not judge this run's heart rate against its pace";
    else {
      usual = [8.5, 9.5, 10.5].map((v) => `${pyFixed(bm.slope * v + bm.b0In, 0)} bpm at ${v} km/h (${kmhPace(v)} /km)`).join(", ")
        + `. Outdoors in the heat add about ${pyFixed(bm.heat, 0)} bpm` + (bm.source === "Measured" ? "" : " (a guess, not measured)");
    }

    const P = [
      "Be my running coach. Below are my records. Tell me my one next run, in the short form described at the end.",
      "",
      "## The run I picked",
      `- ${dayName(run.run_date)} ${run.run_date.slice(8, 10)} ${month(run.run_date)} ${run.run_date.slice(0, 4)}, ${runEnv.toLowerCase()}. Goal: ${goal}. `
        + `How hard it felt: ${rpe ? `${rpe}/10` : "not recorded"}.`,
      ...(whole ? [`- It is one part of a longer run: the whole run was ${pyFixed(whole.distance_m / 1000, 2)} km in `
        + `${hmsStr(whole.duration_sec)} without the breaks, in this order: ${whole.parts.map(partLabel).join(", ")}. `
        + `The figures below cover only the ${partLabel(run)} part.`] : []),
      `- My notes: ${oneLine(notes) || "none"}`,
      `- ${pyFixed(dist / 1000, 2)} km in ${hmsStr(dur)}, average ${kmhPace(avgV)} /km (${pyFixed(avgV, 1)} km/h`
        + (treadmill > 0 ? ", treadmill speed I typed in)" : ")") + (elev >= 3 ? `, ${pyFixed(elev, 0)} m climb` : ""),
    ];
    if (!hrs.length) P.push("- Heart rate: not recorded");
    else {
      P.push(`- Heart rate: average ${pyFixed(mean(hrs), 0)}, highest ${pyFixed(Math.max(...hrs), 0)} bpm. Time in zones: `
        + zonePcts.filter(([, v]) => v >= 1).map(([k, v]) => `${k} ${pyFixed(v, 0)}%`).join(", "));
      if (bm.source !== "Default prior" && Number.isFinite(delta)) {
        P.push(`- Against what the figures under My heart rate predict for this speed: ${signed(delta, 0)} bpm (first half ${signed(h1, 0)}, `
          + `second half ${signed(h2, 0)}). Some rise during a long run is normal`);
      }
    }
    if (hasWx) P.push(`- Weather: ${asFloat(wx.temp_c)}°C, RH ${pyFixed(wx.rh_pct, 0)}%, dew point ${asFloat(wx.dew_c)}°C (${Runs.dewLabel(wx.dew_c)})`);
    const showBlocks = !auto || INTERVAL_GOALS.includes(goal) || !splits.length;
    if (splits.length && !(auto && showBlocks)) {
      P.push("- Each km (pace, average heart rate): " + splits.map((s) => `${s.km}: ${s.pace}, ${s.hr === null ? "—" : pyFixed(s.hr, 0)}`).join("; "));
    }
    if (showBlocks) P.push(`- Every ${block} seconds (minutes since start, pace per km, heart rate):`, ...blockLines);
    P.push("", "## My heart rate",
      "- Zones: " + zones.map((z) => `${z.code} ${z.lo_bpm}–${z.hi_bpm}`).join(", ") + " bpm",
      `- Predicted on a treadmill: ${usual}`, ...context, "", HOW_TO_ANSWER);
    return { text: P.join("\n"), summary: { run_env: runEnv, settled_delta: delta, drift_pct: drift, ef, primary_zone: primary, has_cal: bm.hasCal }, chart };
  }

  // ---------- everything else the records say ----------
  const byDate = (a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0);
  // src: {runs(), sets(), unread(), log(name)}. Each throws if its source cannot be read.
  const logBetween = (src, name, since, until) => src.log(name).filter((e) => since <= e.date && e.date <= until).sort(byDate);

  function coachPain(src, today) {
    const gone = (v) => (v === true ? "gone by next morning" : v === false ? "still there next morning" : "next morning not recorded");
    return logBetween(src, "pain", addDays(today, -20), today).reverse().map((e) => {
      let line = `  - ${e.date}: pain ${e.pain}/10`;
      if (e.pain) {
        const km = e.start_km !== null && e.start_km !== undefined ? `, from km ${general(e.start_km)}` : "";
        line += `, ${oneLine(e.where)}${km}, ${gone(e.gone_next_morning)}`;
      }
      return line;
    });
  }

  // What the pain log allows next. Cautious on purpose.
  function painLimit(src, today) {
    const pain = logBetween(src, "pain", "", today);
    if (!pain.length) return "unknown, no pain is logged. The next run only counts if I start it without pain.";
    const bad = (e) => e.pain >= 6 || (e.pain >= 4 && e.gone_next_morning === false);
    const warn = (e) => e.pain >= 4 || (e.pain > 0 && e.gone_next_morning === false);
    const last = pain[pain.length - 1];
    const said = `${last.pain}/10 on ${last.date}`;
    const recent = pain.filter((e) => e.date >= addDays(today, -6));
    if (!recent.length) return `${warn(last) ? "EASY ONLY" : "unknown"}. The last pain entry is old (${said}). The next run only counts if I start it without pain.`;
    if (bad(last)) {
      return `REST. The newest entry is ${said}` + (last.gone_next_morning === false ? ", still there next morning" : "")
        + ". No running until it has settled and my physio or a doctor has looked at it.";
    }
    if (recent.some(warn)) return "EASY ONLY. Pain reached 4/10 or lasted to the next morning in the last 7 days. My plan says do not increase, and tell my physio.";
    return `OK for the planned run. The newest entry is ${said}.`;
  }

  function coachMorning(src, today) {
    const week = logBetween(src, "morning", addDays(today, -6), today);
    if (!week.length) return [];
    const say = (e) => `soreness ${e.soreness}/10, slept ${general(e.hours_slept)} h, tiredness ${e.tiredness}/10`;
    const last = week[week.length - 1];
    const out = [last.date === today ? `  - Today: ${say(last)}` : `  - Today: not recorded. Newest, ${last.date}: ${say(last)}`];
    if (week.length >= 3) {
      const of = (k) => mean(week.map((e) => Number(e[k])));
      out.push(`  - Average of ${week.length} mornings in the last 7 days: soreness ${pyFixed(of("soreness"), 0)}/10, `
        + `slept ${pyFixed(of("hours_slept"), 1)} h, tiredness ${pyFixed(of("tiredness"), 0)}/10`);
    }
    return out;
  }

  function coachRehab(src, today) {
    const every = logBetween(src, "rehab", "", today);
    if (!every.length) return [];
    const entries = every.filter((e) => e.date >= addDays(today, -13));
    if (!entries.length) return [`  - None logged in the last 2 weeks. Newest: ${every[every.length - 1].date}.`];
    const byName = new Map(Log.PHYSIO.map((name) => [name.toLowerCase(), []]));
    for (const e of entries) {
      const key = oneLine(e.exercise).toLowerCase();
      if (!byName.has(key)) byName.set(key, []);
      byName.get(key).push(e);
    }
    return [...byName].map(([key, done]) => {
      if (!done.length) return `  - ${Log.PHYSIO.find((n) => n.toLowerCase() === key)}: none logged`;
      const e = done[done.length - 1];
      const weight = e.weight_kg !== null && e.weight_kg !== undefined ? `${general(e.weight_kg)} kg` : "body weight";
      const note = e.notes ? `, note: ${oneLine(e.notes)}` : "";
      return `  - ${oneLine(e.exercise)}: on ${new Set(done.map((d) => d.date)).size} day(s), newest ${e.date} ${e.sets}×${e.reps} (${weight})${note}`;
    });
  }

  function coachExperiments(src, today) {
    return src.log("experiments").filter((c) => c.started && c.started <= today && Log.endDate(c) >= today)
      .map((c) => `  - ${oneLine(c.question)} Changing: ${oneLine(c.change)}. Until ${Log.endDate(c)}.`);
  }

  // Every run with its Singapore date, oldest first. Walks left out.
  const coachRuns = (src) => groupMixed(src.runs()).filter((m) => m.sport !== "walking")
    .sort((a, b) => Date.parse(a.start_time_utc) - Date.parse(b.start_time_utc))
    .map((m) => [sgDate(m.start_time_utc), m]);

  // Strava's "Dec 5, 2026, 7:00:00 AM · 5 km"
  function stravaDay(line) {
    const m = /^(\w{3}) (\d{1,2}), (\d{4})/.exec(line);
    return m && MONTHS.includes(m[1]) ? `${m[3]}-${String(MONTHS.indexOf(m[1]) + 1).padStart(2, "0")}-${m[2].padStart(2, "0")}` : "";
  }

  function coachRunning(src, today) {
    const runs = coachRuns(src).filter(([d]) => d <= today);
    if (!runs.length) return [];
    const last = runs[runs.length - 1][0];
    const out = [`  - Last run recorded: ${last}, ${daysBetween(last, today)} day(s) ago. A later one may just not be uploaded.`];
    const monday = weekStart(today);
    const weeks = [];
    for (let i = 7; i >= 0; i--) {
      const week = addDays(monday, -7 * i);
      const km = runs.filter(([d]) => week <= d && d < addDays(week, 7)).map(([, m]) => m.distance_m / 1000);
      weeks.push(`${week.slice(8)} ${month(week)}${i === 0 ? " (not over)" : ""}: `
        + (km.length ? `${pyFixed(sum(km), 1)} km, ${km.length} run(s), longest ${pyFixed(Math.max(...km), 1)}` : "no run recorded"));
    }
    out.push("  - Week starting " + weeks.join("; "));
    for (const [day, m] of runs) {
      if (day < addDays(today, -13)) continue;
      out.push(`  - ${day}: ${pyFixed(m.distance_m / 1000, 1)} km, ${hmsStr(m.duration_sec)}` + (m.avg_hr > 0 ? `, ${pyFixed(m.avg_hr, 0)} bpm` : ""));
    }
    const unread = src.unread().filter((line) => stravaDay(line) >= addDays(monday, -49));
    if (unread.length) out.push(`  - ${unread.length} more run(s) could not be read, so the weeks above may be too low.`);
    return out;
  }

  function coachLifting(src, today) {
    const sets = src.sets();
    if (!sets || !sets.length) return [];
    const day = (s) => String(s.date).slice(0, 10);
    const recent = sets.filter((s) => addDays(today, -9) <= day(s) && day(s) <= today && s.set_type !== "warmup");
    if (!recent.length) return [`  - None recorded in the last 10 days. Newest: ${sets.map(day).sort().pop()}.`];
    const workouts = new Map();
    for (const s of recent) {
      const key = JSON.stringify([s.start_time, s.title]);
      if (!workouts.has(key)) workouts.set(key, []);
      workouts.get(key).push(s);
    }
    const order = (a, b) => (a === b ? 0 : a === null ? 1 : b === null ? -1 : a < b ? -1 : 1);
    return [...workouts.values()]
      .sort((a, b) => Date.parse(String(a[0].start_time).replace(" ", "T")) - Date.parse(String(b[0].start_time).replace(" ", "T")) || order(a[0].title, b[0].title))
      .map((rows) => {
        const names = new Map();
        for (const s of rows) {
          if (s.exercise_title === null) continue;
          if (!names.has(s.exercise_title)) names.set(s.exercise_title, []);
          names.get(s.exercise_title).push(s);
        }
        const done = [...names].map(([name, g]) => {
          const note = oneLine(g[0].exercise_notes);
          return `${name} ${g.length} set(s)` + (note ? ` (note: ${note})` : "");
        });
        const note = oneLine(rows[0].description);
        return `  - ${String(rows[0].start_time).slice(0, 10)} ${oneLine(rows[0].title)}${note ? ` (note: ${note})` : ""}: ${done.join(", ")}`;
      });
  }

  function sessionLine(day, p) {
    let minutes = null;
    const [n, rep] = p.what.split(" × ");
    if (p.name === "Threshold" && rep in Race.REP_KMH) { // warm-up, reps with 2 min between, cool-down
      minutes = 15 + ((Number(n) * parseFloat(rep)) / Race.REP_KMH[rep]) * 60 + 2 * (Number(n) - 1);
    } else if (p.name === "Long run") minutes = (parseFloat(p.what) / Race.EASY_KMH) * 60;
    const sub = (k) => (p[k] ? ` (${p[k]})` : "");
    const note = p.name === "Long run" ? "" : ` ${p.note}`;
    return `${dayName(day)} ${Number(day.slice(8))} ${month(day)}: ${p.name}, ${p.what}` + (minutes ? `, about ${pyFixed(minutes, 0)} min in all` : "")
      + `. Pace ${p.pace}${sub("pace_sub")}. Heart rate ${p.hr[0].toLowerCase()}${p.hr.slice(1)}${sub("hr_sub")}.${note}`;
  }

  function coachPlan(src, today) {
    const { RACE_DATE, RACE_NAME, PLAN_START, WEEKS } = Race;
    if (today > RACE_DATE) return [`  - The ${RACE_NAME} on ${RACE_DATE} is over and no run is planned. Suggest one short easy run.`];
    const left = daysBetween(today, RACE_DATE);
    const out = [`  - Race: ${RACE_NAME}, ${dayName(RACE_DATE)} ${Number(RACE_DATE.slice(8))} ${month(RACE_DATE)} ${RACE_DATE.slice(0, 4)}, ${left} days away. `
      + "Goal: under 2:30 (7:00 /km). Most runs are on a treadmill because of the heat."];
    if (today >= PLAN_START) {
      const cur = Race.weekIndex(today);
      out.push(`  - This is week ${cur + 1} of ${WEEKS.length}` + (WEEKS[cur][4] ? ` (${WEEKS[cur][4]})` : ""));
    }
    const runs = coachRuns(src);
    const longest = Math.max(0, ...runs.filter(([d]) => addDays(today, -55) <= d && d <= today).map(([, m]) => m.distance_m / 1000));
    if (longest && left <= 21) out.push(`  - The race is 21.1 km. My longest run in the last 8 weeks was ${pyFixed(longest, 1)} km.`);
    const ran = new Map();
    for (const [d, m] of runs) ran.set(d, (ran.get(d) || 0) + m.distance_m / 1000);
    const saturdayDone = (d) => weekday(d) === 6 && d !== RACE_DATE && ran.has(addDays(d, -1));
    for (let i = 6; i > 0; i--) {
      const day = addDays(today, -i), p = Race.plannedRun(day);
      if (p && weekday(day) !== 5 && !saturdayDone(day)) { // the long run may be on either weekend day
        out.push(`  - Planned ${dayName(day)} ${Number(day.slice(8))} ${month(day)}: ${p.name}, ${p.what}. `
          + (ran.has(day) ? `Ran ${pyFixed(ran.get(day), 1)} km.` : "No run recorded."));
      }
    }
    if (ran.has(today)) out.push(`  - Already ran ${pyFixed(ran.get(today), 1)} km today, so the next run is on a later day.`);
    const coming = [];
    for (let day = today > PLAN_START ? today : PLAN_START; coming.length < 3 && day <= RACE_DATE; day = addDays(day, 1)) {
      const p = Race.plannedRun(day);
      if (p && !ran.has(day) && !saturdayDone(day)) {
        const weekend = p.name === "Long run" && weekday(day) === 5;
        coming.push(sessionLine(day, p) + (weekend ? " Sunday is fine too." : ""));
        if (weekend) day = addDays(day, 1);
      }
    }
    out.push("  - Planned next:", ...coming.map((line, i) => `    ${i + 1}. ${line}`));
    out.push("  - My plan's rules: " + Race.RULES.slice(0, 3).join(" "));
    return out;
  }

  // The prompt's facts beyond the picked run. What decides the next run comes last, next to the instructions.
  function context(src, today) {
    const out = [], empty = [];
    for (const [title, build] of [["Running", coachRunning], ["Lifting, last 10 days", coachLifting],
      ["Rehab exercises from my physio, last 2 weeks", coachRehab], ["Experiments running now", coachExperiments],
      ["Sleep, soreness and tiredness", coachMorning], ["Pain after runs, last 3 weeks", coachPain], ["My race plan", coachPlan]]) {
      let lines;
      try { lines = build(src, today); } catch { lines = ["  - Could not be read, so treat this as unknown."]; } // one bad source must not stop the prompt
      if (lines.length) out.push("", `## ${title}`, ...lines);
      else if (!title.startsWith("Experiments")) empty.push(title);
    }
    let limit;
    try { limit = painLimit(src, today); } catch { limit = "unknown, the pain log could not be read. The next run only counts if I start it without pain."; }
    out.push("", "## Now", `  - Today is ${dayName(today)} ${Number(today.slice(8))} ${month(today)} ${today.slice(0, 4)}.`);
    if (empty.length) out.push(`  - Not recorded: ${empty.join("; ")}.`);
    out.push(`  - My pain limit: ${limit}`);
    return out;
  }

  // The goal the race plan had for that day, so it rarely needs picking by hand.
  function goal(day) {
    const p = Race.plannedRun(day);
    const goals = { Threshold: INTERVAL_GOALS[0], Calibration: INTERVAL_GOALS[2], "Long run": "Long run", [Race.RACE_NAME]: "Tempo / steady state" };
    return goals[p?.name] || "Zone 2 aerobic base";
  }

  // ---------- fitness trend ----------
  function trendChange(earlier, recent) {
    const e = earlier.filter(Number.isFinite), r = recent.filter(Number.isFinite);
    if (e.length < 3 || r.length < 3) return { verdict: "not enough data" };
    const spread = (list) => sum(list.map((v) => (v - mean(list)) ** 2)) / (list.length - 1) / list.length;
    const va = spread(e), vb = spread(r), diff = (mean(e) - mean(r)) * 60;
    let half = 0;
    if (va + vb > 0) {
      const freedom = (va + vb) ** 2 / ((va ? va ** 2 / (e.length - 1) : 0) + (vb ? vb ** 2 / (r.length - 1) : 0));
      let lo = 0, hi = 1000; // the t with 2.5% above it
      for (let i = 0; i < 100; i++) {
        const t = (lo + hi) / 2;
        if (Today.incompleteBeta(freedom / (freedom + t * t), freedom / 2, 0.5) > 0.05) lo = t; else hi = t;
      }
      half = lo * Math.sqrt(va + vb) * 60;
    }
    const low = diff - half, high = diff + half;
    return { verdict: low > 0 ? "faster" : high < 0 ? "slower" : "no clear change", diff, low, high };
  }

  // One plain sentence on whether easy-effort pace is changing, or "" if there is nothing to say yet.
  function trendLine(clean, settings, zones, metaById) {
    const easy = zones[1].mid_bpm, models = {};
    let rows = [];
    for (const env of ["Outdoor", "Indoor"]) {
      const own = clean.filter((r) => r.is_indoor === (env === "Indoor"));
      const m = own.length ? Model.fitHrSpeedModel(own, 1, Boolean(settings.weight_settled), Number(settings.half_life_days)) : null;
      if (!m) continue;
      models[env] = m;
      for (const [id, info] of Object.entries(m.run_intercepts)) {
        if (info.n < 8 || !info.time) continue;
        const v = (easy - info.a) / m.coeffs[0];
        const dew = weatherOf(metaById[id] || {}).dew_c;
        rows.push({ time: info.time, env, a: info.a, dew: dew ?? null, hr: info.hr_mean, pace: v > 4 ? 60 / v : NaN });
      }
    }
    if (!rows.length) return "";
    rows.sort((a, b) => a.time - b.time);

    // Outdoor runs: take the weather out, so a hot month is not mistaken for lost fitness.
    const heat = Model.fitHeatModel(models.Outdoor, metaById, Number(settings.half_life_days));
    let adjusted = false;
    if (heat && heat.p < 0.2) {
      for (const r of rows) {
        if (r.env !== "Outdoor" || r.dew === null) continue;
        const v = (easy - (r.a - heat.slope_bpm_per_c * (Number(r.dew) - heat.dew_ref))) / models.Outdoor.coeffs[0];
        r.pace = v > 4 ? 60 / v : NaN;
        adjusted = true;
      }
    }
    const counts = new Map();
    for (const r of rows) counts.set(r.env, (counts.get(r.env) || 0) + 1);
    const top = [...counts].reduce((a, b) => (b[1] > a[1] ? b : a))[0];
    const env = top.toLowerCase();
    let e = rows.filter((r) => r.env === top && Number.isFinite(r.pace));
    if (e.length < 6) return `Fitness trend: log ${6 - e.length} more ${env} run(s) to unlock it.`;
    // only runs whose own heart rate was near the easy zone: far-away runs are extrapolated
    const near = e.filter((r) => Math.abs(r.hr - easy) <= 25);
    if (near.length >= 6) e = near;
    const res = trendChange(e.slice(-8, -3).map((r) => r.pace), e.slice(-3).map((r) => r.pace));
    const note = adjusted && env === "outdoor" ? " (weather taken out)" : "";
    const f = (v) => pyFixed(v, 0);
    if (res.verdict === "faster") return `Fitness trend: your last 3 ${env} runs project ${f(res.diff)} s/km faster (likely ${f(res.low)} to ${f(res.high)}) at ${easy} bpm than the runs before them${note}. A few runs can mislead, so see if it lasts.`;
    if (res.verdict === "slower") {
      return `Fitness trend: your last 3 ${env} runs are ${f(-res.diff)} s/km slower (likely ${f(-res.high)} to ${f(-res.low)}) at ${easy} bpm than before${note}, `
        + "which is often tiredness or poor sleep rather than lost fitness.";
    }
    if (res.verdict === "no clear change") return `Fitness trend: no clear change at ${easy} bpm over your recent ${env} runs${note}.`;
    return `Fitness trend: log more ${env} runs to unlock it.`;
  }

  const api = { HOW_TO_ANSWER, INTERVAL_GOALS, GOALS, bundle, context, painLimit, goal, trendChange, trendLine };
  if (node) { module.exports = api; return; }

  // ---------- drawing ----------
  const $ = (id) => document.getElementById(id);
  const DATA = "sample/ian/";
  const KEPT = "coach-prompt"; // carries the prompt over the reload that follows a saved treadmill speed
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  let data = null, options = new Map(), day = "", drawnFor = 0;
  let picked = "", part = 0, made = null;

  const current = () => { const run = options.get(picked); return run.parts ? run.parts[part] : run; };
  const longestPart = (run) => (run.parts ? run.parts.reduce((best, p, j) => (p.distance_m > run.parts[best].distance_m ? j : best), 0) : 0);

  function runLabel(m) {
    const temp = weatherOf(m).temp_c;
    const env = m.parts ? "Indoor + outdoor" : m.is_indoor === null || m.is_indoor === undefined ? "?" : m.is_indoor ? "Indoor" : "Outdoor";
    return `${m.run_date} ${env} ${pyFixed(m.distance_m / 1000, 2)} km · ${hmsStr(m.duration_sec)}`
      + (temp !== null && temp !== undefined ? ` · ${pyFixed(temp, 0)}°C` : "");
  }

  const choice = (id, label, choices, value) => `<label class="field">${label}<select id="${id}">${choices.map(([v, text]) =>
    `<option value="${esc(v)}"${String(v) === String(value) ? " selected" : ""}>${esc(text)}</option>`).join("")}</select></label>`;

  function drawForm(trend) {
    const run = options.get(picked), m = current();
    const saved = Number(m.treadmill_kmh || 0);
    $("coach").innerHTML = (trend ? `<p class="card">${esc(trend)}</p>` : "")
      + choice("c-run", "Workout", [...options].map(([id, r]) => [id, runLabel(r)]), picked)
      + (run.parts ? '<p class="note">Heart rate is compared one part at a time, because indoor and outdoor differ. The prompt also describes the whole run.</p>'
        + choice("c-part", "Part", run.parts.map((p, j) => [j, `${j + 1}. ${partLabel(p)}`]), part) : "")
      + `<div class="pair">${choice("c-goal", "Goal", GOALS.map((g) => [g, g]), goal(m.run_date))}
        ${choice("c-rpe", "How hard it felt (1–10)", [["", "Not set"], ...[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((v) => [v, v])], "")}</div>
      <details class="all-weeks"><summary class="glass">More options</summary>
        ${choice("c-env", "Environment", ["Auto", "Outdoor", "Indoor"].map((v) => [v, v]), "Auto")}
        ${choice("c-block", "Detail", [[0, "Auto (each km, or each minute for intervals)"], [60, "Every 60 s"], [30, "Every 30 s"], [10, "Every 10 s (short reps)"], [120, "Every 120 s"]], 0)}</details>
      <label class="field" id="c-tm-box"${m.is_indoor ? "" : " hidden"}>Constant treadmill speed (km/h, 0 = use watch)
        <input type="number" id="c-tm" min="0" max="22" step="0.1" inputmode="decimal" value="${saved.toFixed(1)}">
        <small>Use on steady treadmill runs when the wrist speed drifted from the belt speed. Generate prompt saves it with the run, so your distances and totals use it too. Set 0 to go back to the watch.</small></label>
      <label class="field">Context (sleep, soreness, shoes, incline…)<input type="text" id="c-notes" placeholder="e.g. 5 h sleep, heavy legs from gym"></label>
      <p class="error" id="c-error" role="alert"></p>
      <button type="button" class="glass primary" id="c-go">Generate prompt</button>
      <div id="c-out"></div>`;
    $("c-run").addEventListener("change", (e) => { picked = e.target.value; part = longestPart(options.get(picked)); drawForm(trend); $("c-run").focus(); });
    $("c-part")?.addEventListener("change", (e) => { part = Number(e.target.value); drawForm(trend); $("c-part").focus(); });
    $("c-env").addEventListener("change", (e) => { $("c-tm-box").hidden = !(m.is_indoor || e.target.value === "Indoor"); });
    $("c-go").addEventListener("click", generate);
    drawOutput();
  }

  // Everything the context needs, read now so a new log entry is in the next prompt.
  async function sources() {
    const tried = (work) => work().then((value) => () => value, (error) => () => { throw error; });
    const [runs, history] = await Promise.all([tried(Runs.loadAll), tried(Runs.history)]);
    return { runs, sets: () => history().sets, unread: () => Training.unreadStrava(history()), log: (name) => Log.load(name) };
  }

  async function generate() {
    const button = $("c-go"), m = current();
    const value = (id) => $(id).value;
    const answers = { env: value("c-env"), goal: value("c-goal"), rpe: Number(value("c-rpe")) || null, notes: value("c-notes"), blockSec: Number(value("c-block")) };
    const saved = Number(m.treadmill_kmh || 0);
    let treadmill = saved;
    if (!$("c-tm-box").hidden) treadmill = Math.min(Math.max(Number(value("c-tm")) || 0, 0), 22);
    button.disabled = true;
    button.textContent = "Working it out…";
    $("c-error").textContent = "";
    try {
      const changed = Boolean(m.is_indoor) && treadmill !== saved;
      let meta = data.meta, run = m;
      if (changed) {
        await Store.updateMeta({ [m.run_id]: { treadmill_kmh: treadmill || null } });
        meta = await Runs.loadRuns();
        run = meta.find((x) => x.run_id === m.run_id);
      }
      const file = await Store.fetch(DATA + "runs/" + encodeURIComponent(run.run_id) + ".parquet", { cache: "no-store" });
      if (!file.ok) throw new Error("the run file is missing");
      const result = bundle({
        readings: Runs.points(await file.arrayBuffer()), run, meta, settings: data.settings, zones: data.zones,
        calPoints: data.cal, clean: data.clean, treadmill, context: context(await sources(), day), ...answers,
      });
      made = { ...result, runId: run.run_id, date: run.run_date };
      if (changed) { // the other tabs were already drawn with the old distance
        const typed = Object.fromEntries(["c-goal", "c-rpe", "c-env", "c-block", "c-notes"].map((id) => [id, value(id)]));
        sessionStorage.setItem(KEPT, JSON.stringify({ ...made, typed }));
        sessionStorage.setItem("flash", JSON.stringify([`Treadmill speed saved${window.REAL ? "" : " in this browser"}. ${Store.said || ""} This part now counts as ${pyFixed(run.distance_m / 1000, 2)} km.`]));
        location.reload();
        return;
      }
      drawOutput();
      $("c-out").scrollIntoView({ block: "start" });
    } catch (e) {
      $("c-error").textContent = `The prompt could not be made: ${e.message}.`;
    }
    button.disabled = false;
    button.textContent = "Generate prompt";
  }

  function chartSvg(rows, env) {
    const W = 340, H = 170, LEFT = 28, TOP = 6, BOTTOM = 22;
    const values = rows.flatMap((r) => [r.actual_hr, r.expected_hr]).filter(Number.isFinite);
    if (!values.length) return "";
    const lo = Math.floor(Math.min(...values) / 10) * 10, hi = Math.max(Math.ceil(Math.max(...values) / 10) * 10, lo + 10);
    const tMax = Math.max(rows[rows.length - 1].time_min, 1);
    const x = (t) => LEFT + (t / tMax) * (W - LEFT - 6);
    const y = (v) => TOP + ((hi - v) / (hi - lo)) * (H - TOP - BOTTOM);
    const path = (key) => {
      let out = "", drawing = false;
      for (const r of rows) {
        if (!Number.isFinite(r[key])) { drawing = false; continue; }
        out += `${drawing ? "L" : "M"}${x(r.time_min).toFixed(1)} ${y(r[key]).toFixed(1)}`;
        drawing = true;
      }
      return out;
    };
    let marks = "";
    for (let k = 0; k <= 4; k++) {
      const at = TOP + (k / 4) * (H - TOP - BOTTOM);
      marks += `<line x1="${LEFT}" x2="${W - 6}" y1="${at}" y2="${at}" class="grid"/><text x="${LEFT - 4}" y="${at + 3}" text-anchor="end">${Math.round(hi - (k / 4) * (hi - lo))}</text>`;
      marks += `<text x="${x((k / 4) * tMax)}" y="${H - 8}" text-anchor="${k === 4 ? "end" : "middle"}">${Math.round((k / 4) * tMax)}</text>`;
    }
    return `<div class="card"><div class="key"><span class="k-hurt">Actual heart rate</span><span class="k-ran">Expected (${env.toLowerCase()}), dashed</span></div>
      <svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Actual and expected heart rate against minutes run">${marks}
      <path d="${path("expected_hr")}" class="l-exp"/><path d="${path("actual_hr")}" class="l-hr"/></svg><p class="note">Minutes run along the bottom.</p></div>`;
  }

  // Phones only allow copying straight from a tap. The older way covers a page opened over plain http.
  async function copy(box, button) {
    let done = false;
    try { await navigator.clipboard.writeText(box.value); done = true; } catch {
      box.focus({ preventScroll: true });
      box.setSelectionRange(0, box.value.length);
      done = document.execCommand("copy");
    }
    button.textContent = done ? "Copied ✓" : "Could not copy: press and hold the text to copy it";
    if (done) setTimeout(() => (button.textContent = "Copy prompt"), 2500);
  }

  function drawOutput() {
    const out = $("c-out");
    if (!made) { out.innerHTML = ""; return; }
    const { summary: s, chart, text } = made;
    const metric = (label, value) => `<div><span>${label}</span><b>${esc(value)}</b></div>`;
    out.innerHTML = (made.runId !== current().run_id ? '<p class="card">This prompt is for a different run. Tap <b>Generate prompt</b> to refresh it.</p>' : "")
      + `<div class="metrics four">${metric("vs baseline", Number.isFinite(s.settled_delta) ? `${signed(s.settled_delta, 1)} bpm` : "—")}
        ${metric("Decoupling", Number.isFinite(s.drift_pct) ? `${signed(s.drift_pct, 1)}%` : "—")}${metric("Main zone", s.primary_zone)}
        ${metric("Size", `~${Math.floor([...text].length / 4).toLocaleString("en-US")} tok`)}</div>
      ${chartSvg(chart, s.run_env)}
      <p class="note">Tap Copy prompt, then paste into your AI chat. The answer should start with your next run. Ask "tell me more" for detail.</p>
      <button type="button" class="glass wide primary" id="c-copy">Copy prompt</button>
      <textarea id="c-text" class="prompt" readonly rows="14" aria-label="The prompt"></textarea>
      <button type="button" class="glass wide" id="c-save">Download .md</button>`;
    $("c-text").value = text;
    $("c-copy").addEventListener("click", (e) => copy($("c-text"), e.currentTarget));
    $("c-save").addEventListener("click", () => {
      const url = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
      const a = Object.assign(document.createElement("a"), { href: url, download: `coach_ian_${made.date}.md` });
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
  }

  async function open(today) {
    const box = $("coach"), mine = ++drawnFor;
    day = today;
    if (location.protocol === "file:") {
      box.innerHTML = '<p class="rest">The coach prompt cannot read your runs when the page is opened on its own. Close it, then double-click <b>Open Running Lab</b> in the web folder.</p>';
      return;
    }
    if (data) return; // keep what was typed and made while looking at another tab
    box.innerHTML = '<p class="rest">Loading runs…</p>';
    try {
      const loaded = await Plan.load();
      if (mine !== drawnFor) return;
      if (!loaded.meta.length) { box.innerHTML = '<p class="rest empty"><b>No runs yet</b><br>Add a workout in More first.</p>'; return; }
      data = loaded;
      // named by the first part's id, which stays the same when a treadmill speed changes the distance
      options = new Map(groupMixed(data.meta).reverse().map((m) => [(m.parts || [m])[0].run_id, m]));
      picked = options.keys().next().value;
      part = longestPart(options.get(picked));
      const kept = sessionStorage.getItem(KEPT);
      let typed = {};
      if (kept) {
        sessionStorage.removeItem(KEPT);
        ({ typed = {}, ...made } = JSON.parse(kept));
        for (const [id, run] of options) {
          const at = (run.parts || [run]).findIndex((p) => p.run_id === made.runId);
          if (at >= 0) { picked = id; part = at; }
        }
        // a missing figure comes back from storage as null
        for (const k of ["settled_delta", "drift_pct"]) made.summary[k] ??= NaN;
        for (const r of made.chart) for (const k of ["actual_hr", "expected_hr"]) r[k] ??= NaN;
      }
      let trend = "";
      try { trend = trendLine(data.clean, data.settings, data.zones, data.metaById); } catch { /* the prompt still works without it */ }
      drawForm(trend);
      for (const [id, value] of Object.entries(typed)) $(id).value = value;
    } catch (e) {
      box.innerHTML = `<p class="rest">The coach prompt could not be loaded: ${esc(e.message)}.</p>`;
    }
  }

  window.Coach = { ...api, open };
})();
