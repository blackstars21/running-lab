// The Today tab: today's run, the morning check and the "What to do next" pointers. The words and sums are a copy
// of app.py's (and morning_line in nav.py); tests/test_web_today.py checks they agree.
// Dates are "YYYY-MM-DD" strings in Singapore time.
"use strict";
(function () {
  const node = typeof module !== "undefined";
  const Race = node ? require("./race.js") : window.Race;
  const Runs = node ? require("./runs.js") : window.Runs;
  const { pyFixed, sgDate } = Runs;

  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const toMs = (day) => Date.parse(day + "T00:00:00Z");
  const addDays = (day, n) => new Date(toMs(day) + n * 864e5).toISOString().slice(0, 10);
  const weekStart = (day) => addDays(day, -((new Date(toMs(day)).getUTCDay() + 6) % 7)); // Monday
  const dayMon = (day) => `${day.slice(8)} ${MONTHS[Number(day.slice(5, 7)) - 1]}`; // "05 Dec"

  // Added up the way Python and numpy do it, so a figure on the edge (3.15) rounds the same way as in the app.
  function sum(list) { // Python's sum(), which keeps track of what each addition loses
    let total = 0, lost = 0;
    for (const v of list) {
      const next = total + v;
      lost += Math.abs(total) >= Math.abs(v) ? total - next + v : v - next + total;
      total = next;
    }
    return total + lost;
  }
  function mean(list) { // numpy's mean(), which adds eight running totals (enough for lists up to 128 long)
    const whole = list.length < 8 ? 0 : list.length - (list.length % 8);
    let total = 0;
    if (whole) {
      const r = list.slice(0, 8);
      for (let i = 8; i < whole; i++) r[i % 8] += list[i];
      total = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
    }
    for (let i = whole; i < list.length; i++) total += list[i];
    return total / list.length;
  }
  const max = (list) => list.reduce((a, b) => (b > a ? b : a));
  const min = (list) => list.reduce((a, b) => (b < a ? b : a));
  const onFoot = (runs) => runs.filter((m) => m.sport !== "walking").map((m) => ({ day: sgDate(m.start_time_utc), km: m.distance_m / 1000 }));
  const between = (rows, a, b) => rows.filter((r) => a <= r.day && r.day <= b);

  // ----- lifting: the muscle lists and set counting, also used by training.js -----
  const MUSCLES = {
    "Chest": ["Chest Press (Machine)", "Incline Bench Press (Dumbbell)", "Chest Fly (Machine)", "Incline Chest Press (Machine)", "Incline Bench Press (Barbell)", "Push Up", "Chest Dip", "Bench Press (Barbell)", "Bench Press (Dumbbell)", "Butterfly (Pec Deck)", "Low Cable Fly Crossovers", "Bench Press (Cable)"],
    "Back": ["Lat Pulldown - Close Grip (Cable)", "Seated Cable Row - V Grip (Cable)", "Lat Pulldown (Cable)", "Pullover (Dumbbell)", "Pull Up", "Bent Over Row (Barbell)", "Pull Up (Weighted)", "Sternum Pull up (Gironda)", "Seated Cable Row - Bar Wide Grip", "Lat Pulldown (Machine)", "Iso-Lateral High Row (Machine)", "Pullover (Machine)"],
    "Shoulders": ["Lateral Raise (Dumbbell)", "Lateral Raise (Machine)", "Rear Delt Reverse Fly (Machine)", "Shoulder Press (Dumbbell)", "Seated Overhead Press (Barbell)", "Seated Overhead Press (Dumbbell)", "Overhead Press (Dumbbell)", "Overhead Press (Barbell)", "Single Arm Lateral Raise (Cable)"],
    "Traps": ["Shrug (Barbell)", "Horizontal Kelso Shrugs", "Pulldown Kelso Shrugs"],
    "Biceps": ["Bicep Curl (Barbell)", "Bicep Curl (Cable)", "Hammer Curl (Cable)", "Bicep Curl (Dumbbell)", "Seated Incline Curl (Dumbbell)", "Hammer Curl (Dumbbell)", "Preacher Curl (Barbell)", "Behind the Back Curl (Cable)", "Preacher Curl (Machine)"],
    "Triceps": ["Triceps Rope Pushdown", "Triceps Pushdown", "Overhead Triceps Extension (Cable)", "Triceps Extension (Dumbbell)", "JM Press (Barbell)", "Single Arm Triceps Pushdown (Cable)", "Single Arm Tricep Extension (Dumbbell)"],
    "Forearms": ["Single Arm Wrist Curl", "Cable Extensors", "Reverse Curl (Dumbbell)", "Behind the Back Wrist Curl (Barbell)", "Behind-the-back Wrist Cable Curl", "Farmers Walk"],
    "Abs": ["Dragonfly", "Leg Raise Parallel Bars", "Crunch (Machine)", "Crunch", "Plank Twists", "Hanging Leg Raise", "Hollow Rock", "Plank"],
    "Lower back": ["Back Extension (Weighted Hyperextension)", "Back Extension (Machine)", "Deadlift (Barbell)"],
    "Quads": ["Leg Extension (Machine)", "Leg Press (Machine)", "Squat (Barbell)", "Lunge (Barbell)", "Lunge (Dumbbell)", "Reverse Lunge (Barbell)", "Hack Squat (Machine)"],
    "Hamstrings": ["Romanian Deadlift (Barbell)", "Seated Leg Curl (Machine)"],
    "Glutes": ["Hip Thrust (Machine)", "Reverse Plank"],
    "Calves": ["Seated Calf Raise", "Standing Calf Raise (Barbell)", "Calf Extension (Machine)"],
    "Hip abductors": ["Hip Abduction (Machine)"],
    "Hip adductors": ["Hip Adduction (Machine)"],
  };
  const CONDITIONING = ["Running", "Rowing Machine", "Burpee", "Burpee Broad Jumps", "Tyre Flip", "Wall Ball", "Thruster (Kettlebell)"];
  // Muscles that help in an exercise: each gets half a set.
  const HELPERS = [
    [["Triceps", "Shoulders"], ["Chest Press (Machine)", "Incline Bench Press (Dumbbell)", "Incline Chest Press (Machine)", "Incline Bench Press (Barbell)", "Push Up", "Chest Dip", "Bench Press (Barbell)", "Bench Press (Dumbbell)", "Bench Press (Cable)"]],
    [["Triceps"], ["Shoulder Press (Dumbbell)", "Seated Overhead Press (Barbell)", "Seated Overhead Press (Dumbbell)", "Overhead Press (Dumbbell)", "Overhead Press (Barbell)"]],
    [["Chest"], ["JM Press (Barbell)"]],
    [["Biceps"], ["Lat Pulldown - Close Grip (Cable)", "Seated Cable Row - V Grip (Cable)", "Lat Pulldown (Cable)", "Pull Up", "Bent Over Row (Barbell)", "Pull Up (Weighted)", "Sternum Pull up (Gironda)", "Seated Cable Row - Bar Wide Grip", "Lat Pulldown (Machine)", "Reverse Curl (Dumbbell)", "Iso-Lateral High Row (Machine)"]],
    [["Back"], ["Horizontal Kelso Shrugs", "Pulldown Kelso Shrugs", "Rear Delt Reverse Fly (Machine)"]],
    [["Forearms"], ["Hammer Curl (Cable)", "Hammer Curl (Dumbbell)"]],
    [["Glutes"], ["Squat (Barbell)", "Leg Press (Machine)", "Lunge (Barbell)", "Lunge (Dumbbell)", "Reverse Lunge (Barbell)", "Hack Squat (Machine)"]],
    [["Glutes", "Hamstrings"], ["Deadlift (Barbell)", "Back Extension (Weighted Hyperextension)", "Back Extension (Machine)"]],
    [["Glutes", "Lower back"], ["Romanian Deadlift (Barbell)"]],
    [["Hamstrings"], ["Hip Thrust (Machine)"]],
    [["Lower back"], ["Reverse Plank"]],
    [["Traps"], ["Farmers Walk"]],
  ];

  // Sets per muscle over the rows given: main muscle 1, helpers half. Warm-ups and conditioning are left out.
  function setsPerMuscle(rows) {
    const out = new Map();
    const add = (muscle, n) => out.set(muscle, (out.get(muscle) || 0) + n);
    for (const s of rows) {
      if (s.set_type === "warmup" || CONDITIONING.includes(s.exercise_title)) continue;
      add(Object.keys(MUSCLES).find((m) => MUSCLES[m].includes(s.exercise_title)) || "Unmapped", 1);
      for (const [muscles, names] of HELPERS) if (names.includes(s.exercise_title)) for (const m of muscles) add(m, 0.5);
    }
    return out;
  }

  // ----- the pointers -----
  // The last 7 days compared with the 4 weeks before them. sets: [{date, exercise_title, set_type}] or null.
  function nextSteps(runs, sets, unread, today) {
    const start = addDays(today, -6), base = addDays(start, -28);
    const out = [];
    const runDays = onFoot(runs);
    const lifts = sets && sets.length ? sets.map((s) => ({ ...s, day: s.date.slice(0, 10) })) : null;
    const latest = [...runDays, ...(lifts || [])].map((r) => r.day);
    if (latest.length && max(latest) < start) out.push(`Your newest data is from ${dayMon(max(latest))}. Upload newer exports first.`);

    if (!runDays.length || min(runDays.map((r) => r.day)) > base) {
      out.push("Running: not enough data yet (needs about 5 weeks).");
    } else {
      const recent = between(runDays, start, today).map((r) => r.km);
      const before = runDays.filter((r) => base <= r.day && r.day < start).map((r) => r.km);
      if (!recent.length) {
        out.push(`Running: no run uploaded for the last 7 days. The last was ${dayMon(max(runDays.map((r) => r.day)))}.`);
      } else if (!before.length) {
        out.push("Running: first runs after 4 weeks or more off. Build up gently.");
      } else {
        const long = max(recent), best = max(before), change = (long / best - 1) * 100;
        // the race plan already sets the next long run, so generic advice would contradict it
        const planned = Race.PLAN_START <= today && today <= addDays(Race.RACE_DATE, 7);
        if (change > 10) {
          out.push(`Long run: ${pyFixed(long, 1)} km, ${pyFixed(change, 0)}% longer than your best of the 4 weeks before. `
            + (planned ? "" : "Keep the next one about the same."));
        } else if (change < -10) {
          out.push(`Long run: ${pyFixed(long, 1)} km, shorter than your recent best of ${pyFixed(best, 1)} km. `
            + (planned ? "" : "There is room to build back towards it."));
        } else {
          out.push(`Long run: ${pyFixed(long, 1)} km, in line with your recent best of ${pyFixed(best, 1)} km.`);
        }
        const usual = sum(before) / 4;
        if (sum(recent) > usual * 1.3) {
          out.push(`Distance: ${pyFixed(sum(recent), 1)} km in 7 days against a usual ${pyFixed(usual, 1)} km. `
            + "That is a big step up, so consider an easier week next.");
        }
      }
      // Strava runs that could not be read, listed as "Dec 5, 2026, 7:00:00 AM · 5 km"
      const count = unread.filter((u) => {
        const m = /^(\w{3}) (\d{1,2}), (\d{4}), \d{1,2}:\d\d:\d\d [AP]M$/.exec(u.split(" · ")[0]);
        if (!m || !MONTHS.includes(m[1])) return false;
        const day = `${m[3]}-${String(MONTHS.indexOf(m[1]) + 1).padStart(2, "0")}-${m[2].padStart(2, "0")}`;
        return base <= day && day <= today;
      }).length;
      if (count) out.push(`${count} Strava run(s) from this period could not be read, so running figures may be low.`);
    }

    if (!lifts || min(lifts.map((s) => s.day)) > base) {
      out.push("Lifting: not enough data yet (needs about 5 weeks).");
      return out;
    }
    const thisWeek = between(lifts, start, today);
    if (!thisWeek.length) {
      out.push("Lifting: no workout in the last 7 days.");
      return out;
    }
    const now = setsPerMuscle(thisWeek);
    const usual = setsPerMuscle(lifts.filter((s) => base <= s.day && s.day < start));
    const low = [...usual.keys()].sort()
      .map((m) => [m, usual.get(m) / 4, now.get(m) || 0])
      .filter(([m, u, n]) => m !== "Unmapped" && u >= 2 && n < u / 2)
      .map(([m, u, n]) => `${m} (${n} sets, usually ${pyFixed(u, 0)})`);
    out.push(low.length ? `Muscles low in the last 7 days: ${low.join(", ")}.` : "Lifting: no muscle is far below its usual sets.");
    return out;
  }

  // The continued fraction for the incomplete beta function, used for Student's t.
  function betaPart(x, a, b) {
    const tiny = 1e-300, safe = (v) => (Math.abs(v) < tiny ? tiny : v);
    let c = 1, d = 1 / safe(1 - ((a + b) * x) / (a + 1)), h = d;
    for (let m = 1; m <= 200; m++) {
      for (const step of [(m * (b - m) * x) / ((a + 2 * m - 1) * (a + 2 * m)), (-(a + m) * (a + b + m) * x) / ((a + 2 * m) * (a + 2 * m + 1))]) {
        d = 1 / safe(1 + step * d);
        c = safe(1 + step / c);
        h *= d * c;
      }
      if (Math.abs(d * c - 1) < 1e-15) break;
    }
    return h;
  }
  function logGamma(z) { // z >= 0.5 here
    const g = [676.5203681218851, -1259.1392167224028, 771.32342877765313, -176.61502916214059, 12.507343278686905,
      -0.13857109526572012, 9.9843695780195716e-6, 1.5056327351493116e-7];
    const x = z - 1, t = x + 7.5;
    const s = g.reduce((acc, v, i) => acc + v / (x + i + 1), 0.99999999999980993);
    return 0.5 * Math.log(2 * Math.PI) + (x + 0.5) * Math.log(t) - t + Math.log(s);
  }
  function incompleteBeta(x, a, b) {
    if (x <= 0 || x >= 1) return x <= 0 ? 0 : 1;
    const front = Math.exp(logGamma(a + b) - logGamma(a) - logGamma(b) + a * Math.log(x) + b * Math.log(1 - x));
    return x < (a + 1) / (a + b + 2) ? (front * betaPart(x, a, b)) / a : 1 - (front * betaPart(1 - x, b, a)) / b;
  }

  // True where app.py's compare_blocks says "no clear difference" or "not enough data" (Welch's t-test, 95%).
  function couldBeChance(a, b) {
    if (a.length < 4 || b.length < 4) return true;
    const spread = (list) => sum(list.map((v) => (v - mean(list)) ** 2)) / (list.length - 1) / list.length;
    const va = spread(a), vb = spread(b);
    if (va + vb === 0) return false;
    const t = (mean(b) - mean(a)) / Math.sqrt(va + vb);
    const freedom = (va + vb) ** 2 / (va ** 2 / (a.length - 1) + vb ** 2 / (b.length - 1));
    return incompleteBeta(freedom / (freedom + t * t), freedom / 2, 0.5) >= 0.05;
  }

  function recoveryPointers(runs, pain, morning, today) {
    const start = addDays(today, -6);
    const out = [];
    const recent = pain.filter((e) => start <= e.date && e.date <= today);
    if (!pain.length) {
      out.push("Pain: nothing logged yet, so pain cannot be compared with your distance.");
    } else if (!recent.length) {
      out.push("Pain: no pain entry in the last 7 days.");
    } else {
      const worst = max(recent.map((e) => e.pain));
      const stays = recent.filter((e) => e.gone_next_morning === false);
      if (stays.length) {
        out.push(`Pain: ${stays.length} entr${stays.length === 1 ? "y" : "ies"} in the last 7 days still there `
          + "next morning. Your plan says not to increase that week and to tell your physio.");
      } else if (worst >= 4) {
        out.push(`Pain: up to ${worst}/10 in the last 7 days. Keep the next run easy and watch it.`);
      } else {
        out.push(`Pain: at most ${worst}/10 in the last 7 days.`);
      }
    }

    const km = new Map(), byWeek = new Map();
    for (const r of onFoot(runs)) km.set(weekStart(r.day), (km.get(weekStart(r.day)) || 0) + r.km);
    for (const e of pain) byWeek.set(weekStart(e.date), [...(byWeek.get(weekStart(e.date)) || []), e.pain]);
    const weeks = [...byWeek.keys()].filter((w) => km.has(w));
    if (weeks.length < 8) {
      out.push(`Pain and distance: not enough data yet (${weeks.length} of 8 weeks with a pain entry and a run).`);
    } else {
      const sorted = weeks.map((w) => km.get(w)).sort((a, b) => a - b), half = sorted.length >> 1;
      const mid = sorted.length % 2 ? sorted[half] : (sorted[half - 1] + sorted[half]) / 2;
      const hi = weeks.filter((w) => km.get(w) > mid).map((w) => mean(byWeek.get(w)));
      const lo = weeks.filter((w) => km.get(w) <= mid).map((w) => mean(byWeek.get(w)));
      if (hi.length && lo.length) {
        const gap = mean(hi) - mean(lo);
        // a gap that week-to-week variation could explain is not a pattern
        if (Math.abs(gap) < 1 || couldBeChance(lo, hi)) {
          out.push(`Pain and distance: over ${weeks.length} weeks, no clear link. Pain averages ${pyFixed(mean(hi), 1)}/10 `
            + `in longer weeks and ${pyFixed(mean(lo), 1)}/10 in shorter weeks.`);
        } else {
          out.push(`Pain and distance: over ${weeks.length} weeks, pain averages ${pyFixed(mean(hi), 1)}/10 in weeks `
            + `above ${pyFixed(mid, 0)} km and ${pyFixed(mean(lo), 1)}/10 below, so ${gap > 0 ? "higher" : "lower"} in longer weeks. `
            + "A pattern, not proof.");
        }
      }
    }

    const week = morning.filter((e) => start <= e.date && e.date <= today);
    if (week.length < 3) {
      out.push(`Sleep and tiredness: not enough data yet (${week.length} of 3 morning checks in 7 days).`);
    } else {
      const sleep = mean(week.map((e) => e.hours_slept)), tired = mean(week.map((e) => e.tiredness));
      out.push(`Sleep and tiredness: averaged ${pyFixed(sleep, 1)} h and ${pyFixed(tired, 0)}/10 over ${week.length} mornings.`
        + (sleep < 6.5 ? " That is short, so favour easy running." : ""));
    }
    return out;
  }

  // This week's race-plan long run against the longest run of the last 7 days.
  function planPointers(runs, today) {
    const cur = Race.weekIndex(today);
    if (cur === null || today < Race.PLAN_START) return [];
    const raceDay = `race on Sun ${Number(Race.RACE_DATE.slice(8))} ${MONTHS[Number(Race.RACE_DATE.slice(5, 7)) - 1]}`;
    const long = cur < Race.WEEKS.length - 1 ? `long run ${Race.WEEKS[cur][2]}` : raceDay;
    const recent = between(onFoot(runs), addDays(today, -6), today).map((r) => r.km);
    const seen = recent.length ? `your longest run in the last 7 days was ${pyFixed(max(recent), 1)} km` : "no run in the last 7 days";
    return [`Plan week ${cur + 1}: ${long}; ${seen}.`];
  }

  // All of today's lines, in the app's order. logs(name) reads a saved log and throws if it is damaged.
  function pointers(runs, sets, unread, logs, today) {
    const lines = nextSteps(runs, sets, unread, today);
    try {
      lines.push(...planPointers(runs, today));
      lines.push(...recoveryPointers(runs, logs("pain"), logs("morning"), today));
    } catch {
      lines.push("Pain, sleep and plan pointers could not be read.");
    }
    return lines;
  }

  // What happened to running distance in the 7 days after a saved pointer.
  function pointerReview(entry, runs, today) {
    const day = entry.date;
    if (today < addDays(day, 7)) return "Too soon to review.";
    const total = (a, b) => sum(between(onFoot(runs), a, b).map((r) => r.km));
    return `Distance: ${pyFixed(total(addDays(day, -6), day), 1)} km in the 7 days up to then, `
      + `${pyFixed(total(addDays(day, 1), addDays(day, 7)), 1)} km in the 7 days after.`;
  }

  // One saved copy of each day's pointers. A damaged saved list is left alone.
  const HISTORY_KEY = "running-lab:pointer_log.json";
  function recordPointers(store, lines, today, save) {
    let entries;
    try {
      entries = JSON.parse(store.getItem(HISTORY_KEY) ?? "[]");
      if (!Array.isArray(entries) || !entries.every((e) => e && typeof e.date === "string" && Array.isArray(e.pointers))) return [];
      if (save && lines.length && !entries.some((e) => e.date === today)) {
        entries = [...entries, { date: today, pointers: lines }];
        store.setItem(HISTORY_KEY, JSON.stringify(entries, null, 2));
      }
    } catch {
      return Array.isArray(entries) ? entries : [];
    }
    return entries;
  }

  const WAITING = ["not enough data", "nothing logged", "could not be read", "not logged"];
  const isWaiting = (line) => WAITING.some((w) => line.toLowerCase().includes(w));

  const TAGS = { Running: "t-run", Lifting: "t-lift", Pain: "t-pain", Plan: "t-plan", Sleep: "t-rest" };
  const ENTITIES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#x27;" };
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ENTITIES[c]);
  function pointerHtml(line, muted = false) {
    const m = /^(Running|Lifting|Pain|Sleep|Plan)\b([^:]*):\s*(.*)$/.exec(line);
    let tag = "Note", text = line, cls = "t-data";
    if (m) {
      tag = m[1];
      const mid = m[2].trim().replace(/^and /, "");
      text = mid ? `${mid}: ${m[3]}` : m[3];
      cls = TAGS[tag];
    }
    return `<div class="ptr ${cls}${muted ? " muted" : ""}"><span class="tag">${esc(tag)}</span><span class="txt">${esc(text)}</span></div>`;
  }

  function morningLine(today, morning) {
    const e = morning.filter((x) => x.date === today).at(-1);
    return e
      ? { text: `Morning check done: soreness ${e.soreness}/10, slept ${e.hours_slept} h, tiredness ${e.tiredness}/10.`, done: true }
      : { text: "Morning check not logged yet today (30 seconds).", done: false };
  }

  const api = { MUSCLES, CONDITIONING, HELPERS, setsPerMuscle, weekStart, addDays, nextSteps, recoveryPointers, planPointers, pointers, pointerReview, recordPointers, isWaiting, pointerHtml, morningLine, couldBeChance, incompleteBeta };
  if (node) { module.exports = api; return; }

  // ----- drawing -----
  const $ = (id) => document.getElementById(id);
  let loading = null, drawnFor = 0;
  // The saved runs, read once and shared with the Race tab.
  const runs = () => (loading ||= Runs.loadAll().then((list) => Runs.groupMixed(list)).catch((e) => { loading = null; throw e; }));

  function morningHtml(today) {
    let line;
    try {
      line = morningLine(today, Log.load("morning"));
    } catch {
      line = { text: "Your morning log can't be read right now, so this can't show whether today is done.", done: false };
    }
    return `<div class="mstat${line.done ? " done" : ""}"><span class="dot"></span><p>${esc(line.text)}</p></div>`
      + `<a class="glass wide btn${line.done ? "" : " primary"}" href="#morning">${line.done ? "Change" : "Log"} morning check</a>`;
  }

  function nextHtml(list, history, today, save) {
    const lines = pointers(list, history.sets, Training.unreadStrava(history), (name) => Log.load(name), today);
    const waiting = lines.filter(isWaiting);
    let out = lines.filter((l) => !isWaiting(l)).map((l) => pointerHtml(l)).join("");
    if (waiting.length) {
      out += `<details class="all-weeks" data-name="waiting"><summary class="glass">Waiting on data (${waiting.length})</summary>`
        + `${waiting.map((l) => pointerHtml(l, true)).join("")}</details>`;
    }
    out += '<details class="all-weeks" data-name="how"><summary class="glass">How these are worked out</summary>'
      + '<p class="card">Compares the last 7 days with the 4 weeks before, then your logs. The 10% and 30% limits are rules '
      + "of thumb, not firm limits. Links between pain and distance need several weeks of logs and show a pattern, not a cause.</p></details>";
    let store = null;
    if (window.REAL) {
      // today's pointers are saved only once the passcode has been given, so looking never asks for it
      save = save && window.Store.unlocked() && Array.isArray(window.REAL.logs.pointers);
      store = {
        getItem: () => JSON.stringify(window.REAL.logs.pointers ?? []),
        setItem: (key, text) => {
          const before = window.REAL.logs.pointers, after = JSON.parse(text);
          window.REAL.logs.pointers = after;
          window.Store.saveLog("pointers", before, after).catch(() => { window.REAL.logs.pointers = before; });
        },
      };
    } else {
      try { store = window.localStorage; } catch { /* storage switched off */ }
    }
    const past = store ? recordPointers(store, lines, today, save).filter((e) => e.date !== today).slice(-8).reverse() : [];
    if (past.length) {
      out += '<details class="all-weeks" data-name="past"><summary class="glass">Past pointers and what followed</summary>'
        + past.map((e) => `<div class="card"><b>${esc(e.date)}</b><br>${e.pointers.map(esc).join("<br>")}`
          + `<p class="note"><i>${esc(pointerReview(e, list, today))}</i></p></div>`).join("") + "</details>";
    }
    return out;
  }

  // save: false while previewing another day, so made-up dates never enter the history.
  async function open(today, save) {
    const mine = ++drawnFor;
    const card = (list) => {
      const html = Race.todaysRunHtml(today, list);
      return html ? `<h2 class="section-h">Today's run</h2>${html}` : "";
    };
    $("today-card").innerHTML = card([]);
    $("today-morning").innerHTML = morningHtml(today);
    $("today-week").innerHTML = Race.raceWeekHtml(today);
    let list, history;
    try {
      [list, history] = await Promise.all([runs(), Runs.history()]);
    } catch {
      if (mine === drawnFor) {
        $("today-next").innerHTML = '<p class="rest">The pointers need your runs, which cannot load when the page is opened on its own. '
          + "Double-click <b>Open Running Lab</b> in the web folder.</p>";
      }
      return;
    }
    if (mine !== drawnFor) return;
    $("today-card").innerHTML = card(list);
    const opened = [...$("today-next").querySelectorAll("details[open]")].map((d) => d.dataset.name);
    $("today-next").innerHTML = nextHtml(list, history, today, save);
    for (const name of opened) $("today-next").querySelector(`details[data-name="${name}"]`)?.setAttribute("open", "");
  }

  window.Today = { ...api, runs, open };
})();
