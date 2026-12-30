// The Training tab's calendar, lifts and weekly chart, and More's "Data problems". The sums are the same as
// app.py's; tests/test_web_training.py checks them against it. The run list is in runs.js.
// Dates are "YYYY-MM-DD" strings in Singapore time; a workout's start_time is in the lifter's own time.
"use strict";
(function () {
  const node = typeof module !== "undefined";
  const Race = node ? require("./race.js") : window.Race;
  const Runs = node ? require("./runs.js") : window.Runs;
  const Today = node ? require("./today.js") : window.Today;
  const { pyFixed, pyRound, sgDate } = Runs;
  const { MUSCLES, CONDITIONING, HELPERS, setsPerMuscle, weekStart, addDays } = Today;

  const num = (v) => typeof v === "number" && Number.isFinite(v);
  const sum = (list) => list.reduce((a, b) => a + b, 0);
  const max = (list) => { const l = list.filter(num); return l.length ? l.reduce((a, b) => (b > a ? b : a)) : null; };
  const median = (list) => {
    const s = [...list].sort((a, b) => a - b), h = s.length >> 1;
    return s.length % 2 ? s[h] : (s[h - 1] + s[h]) / 2;
  };
  const group = (list, key) => {
    const out = new Map();
    for (const x of list) {
      const k = key(x);
      if (!out.has(k)) out.set(k, []);
      out.get(k).push(x);
    }
    return out;
  };

  // ---------- lifting ----------
  // Estimated one-rep max (kg), Epley. null for warm-ups, sets without weight or reps, and sets over 12 reps.
  function estimate1rm(s) {
    if (s.set_type === "warmup" || !(s.weight_kg > 0) || !(s.reps >= 1 && s.reps <= 12)) return null;
    return s.reps === 1 ? s.weight_kg : s.weight_kg * (1 + s.reps / 30);
  }

  // One row per workout for one exercise, oldest first. Warm-ups are left out.
  function liftSessions(sets, exercise) {
    const mine = sets.filter((s) => s.exercise_title === exercise && s.set_type !== "warmup");
    return [...group(mine, (s) => s.start_time)].sort((a, b) => (a[0] < b[0] ? -1 : 1)).map(([start_time, rows]) => ({
      start_time, sets: rows.length, top_weight: max(rows.map((r) => r.weight_kg)),
      top_reps: max(rows.map((r) => r.reps)), est_1rm: max(rows.map(estimate1rm)),
    }));
  }

  // The figure to chart: estimated 1RM, else weight, else reps.
  function bestFigure(done) {
    for (const [col, title, unit] of [["est_1rm", "Estimated 1RM", "kg"], ["top_weight", "Top weight", "kg"], ["top_reps", "Most reps in a set", "reps"]]) {
      const values = done.filter((d) => num(d[col])).map((d) => [d.start_time, d[col]]);
      if (values.length) return { col, title, unit, values };
    }
    return null;
  }

  // Monthly strength score for one muscle group: 100 = your usual level.
  function strengthIndex(sets, muscle) {
    const scores = [];
    for (const exercise of MUSCLES[muscle] || []) {
      const done = liftSessions(sets, exercise).filter((d) => num(d.est_1rm));
      if (done.length < 3) continue;
      const usual = median(done.map((d) => d.est_1rm));
      for (const d of done) scores.push({ month: d.start_time.slice(0, 7), score: (d.est_1rm / usual) * 100, exercise });
    }
    return [...group(scores, (s) => s.month)].sort((a, b) => (a[0] < b[0] ? -1 : 1)).map(([month, rows]) => ({
      month, score: median(rows.map((r) => r.score)), exercises: new Set(rows.map((r) => r.exercise)).size,
    }));
  }

  // [week, sets] for one muscle, from its first week to the week of the newest workout; empty weeks are 0.
  function muscleWeeks(sets, muscle) {
    if (!sets.length) return [];
    const byWeek = new Map();
    for (const [week, rows] of group(sets, (s) => weekStart(s.date.slice(0, 10)))) {
      const n = setsPerMuscle(rows).get(muscle);
      if (n !== undefined) byWeek.set(week, n);
    }
    if (!byWeek.size) return [];
    const last = weekStart(sets.map((s) => s.date.slice(0, 10)).sort().at(-1));
    const out = [];
    for (let w = [...byWeek.keys()].sort()[0]; w <= last; w = addDays(w, 7)) out.push([w, byWeek.get(w) || 0]);
    return out;
  }

  // Exercises with their workout counts, most often first; ties by name.
  function exerciseCounts(sets) {
    const byName = group(sets, (s) => s.exercise_title);
    return [...byName.keys()].sort()
      .map((name) => [name, new Set(byName.get(name).map((s) => s.start_time)).size])
      .sort((a, b) => b[1] - a[1]);
  }
  const known = () => new Set([...Object.values(MUSCLES).flat(), ...CONDITIONING]);
  const unmapped = (sets) => [...new Set(sets.map((s) => s.exercise_title))].filter((n) => !known().has(n)).sort();

  // ---------- weekly running and the calendar ----------
  // [week, all km, longest run km] for every week from the first run to the last. Walks are left out.
  function weeklyRunning(runs) {
    const kept = runs.filter((m) => m.sport !== "walking").map((m) => [weekStart(sgDate(m.start_time_utc)), m.distance_m / 1000]);
    if (!kept.length) return [];
    const weeks = group(kept, (r) => r[0]), keys = [...weeks.keys()].sort();
    const out = [];
    for (let w = keys[0]; w <= keys.at(-1); w = addDays(w, 7)) {
      const km = (weeks.get(w) || []).map((r) => r[1]);
      out.push([w, sum(km), km.length ? Math.max(...km) : 0]);
    }
    return out;
  }

  // Per day: run km (null if no run) and whether there was a gym workout.
  function activityDays(runs, sets) {
    const days = {};
    const day = (d) => (days[d] ||= { run_km: null, gym: false });
    for (const m of runs) {
      if (m.sport === "walking") continue;
      const d = day(sgDate(m.start_time_utc));
      d.run_km = (d.run_km || 0) + (m.distance_m || 0) / 1000;
    }
    for (const s of sets || []) if (s.exercise_title !== "Running") day(String(s.date)).gym = true;
    return days;
  }

  // "2026-12" -> Monday-first weeks of dates; days outside the month are null.
  function monthWeeks(month) {
    const first = `${month}-01`;
    const cells = Array((new Date(first + "T00:00:00Z").getUTCDay() + 6) % 7).fill(null);
    for (let d = first; d.startsWith(month); d = addDays(d, 1)) cells.push(d);
    while (cells.length % 7) cells.push(null);
    return Array.from({ length: cells.length / 7 }, (_, i) => cells.slice(i * 7, i * 7 + 7));
  }
  function shiftMonth(month, step) {
    const i = Number(month.slice(0, 4)) * 12 + Number(month.slice(5)) - 1 + step;
    return `${Math.floor(i / 12)}-${String((i % 12) + 1).padStart(2, "0")}`;
  }

  // ---------- data problems ----------
  // Workouts whose estimated 1RM moved more than 35% from the time before. Newest first.
  function liftJumps(sets, limit = 0.35) {
    const rows = [];
    for (const exercise of new Set(sets.map((s) => s.exercise_title))) {
      const done = liftSessions(sets, exercise).filter((d) => num(d.est_1rm));
      for (let i = 1; i < done.length; i++) {
        const before = done[i - 1].est_1rm, after = done[i].est_1rm;
        if (Math.abs(after / before - 1) > limit) rows.push({ date: done[i].start_time, exercise, before, after });
      }
    }
    return rows.sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0));
  }

  // [run, what is wrong] for runs whose figures look wrong or are missing.
  function oddRuns(runs) {
    const out = [];
    for (const m of runs) {
      const km = m.distance_m / 1000, pace = km > 0 ? m.duration_sec / km : 0;
      if (km < 0.5) out.push([m, "shorter than 0.5 km"]);
      else if (!(pace >= 180 && pace <= 900)) out.push([m, "pace faster than 3:00 or slower than 15:00 per km"]);
      else if (!(num(m.avg_hr) && m.avg_hr > 0)) out.push([m, "no heart rate"]);
    }
    return out;
  }

  // Runs listed by Strava that did not make it into the database. past: what Runs.readHistory gives.
  function unreadStrava(past) {
    if (!past.runs.length || !past.listed) return [];
    const read = new Set(past.runs.map((m) => m.file_name));
    return past.listed.filter((r) => String(r["Activity Type"]).toLowerCase().includes("run")
        && (typeof r.Filename !== "string" || !read.has(r.Filename.replace(/\/+$/, "").split("/").at(-1).replace(/\.gz$/, ""))))
      .map((r) => `${r["Activity Date"]} · ${r.Distance} km`);
  }

  // The tables of "Data problems": {title, note, head, rows}. saved: the app's own runs.
  function problems(past, saved) {
    const runs = Runs.combineRuns(past.runs, saved), km = (m) => Number(pyFixed(m.distance_m / 1000, 2));
    const out = [
      { title: "Strava runs that could not be read", note: "Their files have no recorded points, so they are missing from every total.",
        head: ["Run"], rows: unreadStrava(past).map((r) => [r]) },
      { title: "Runs with odd or missing figures", note: "Worth checking before trusting trends.",
        head: ["Date", "km", "Problem"], rows: oddRuns(runs).reverse().map(([m, why]) => [sgDate(m.start_time_utc), km(m), why]) },
    ];
    if (past.runs.length) {
      out.push({ title: "Saved in the app but not in the Strava export", note: "They are still counted here.",
        head: ["Date", "km"], rows: saved.filter((m) => !Runs.findDuplicate(m, past.runs)).map((m) => [sgDate(m.start_time_utc), km(m)]) });
    }
    if (!past.sets) return out;
    out.push(
      { title: "Exercises with no muscle group", note: "Add these to the muscle list so their sets are counted properly.",
        head: ["Exercise"], rows: unmapped(past.sets).map((n) => [n]) },
      { title: "Big jumps in lifting strength", note: "Estimated 1RM moved over 35% in one go. Often a different machine, sometimes a typing mistake.",
        head: ["Date", "Exercise", "Before kg", "After kg"],
        rows: liftJumps(past.sets).map((r) => [dayMonthYear(r.date), r.exercise, Number(pyFixed(r.before, 1)), Number(pyFixed(r.after, 1))]) });
    return out;
  }

  const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const monthName = (d) => MONTHS[Number(d.slice(5, 7)) - 1];
  const dayMonth = (d) => `${d.slice(8, 10)} ${monthName(d).slice(0, 3)}`;
  const dayMonthYear = (d) => `${dayMonth(d)} ${d.slice(0, 4)}`;

  const api = { estimate1rm, liftSessions, bestFigure, strengthIndex, muscleWeeks, exerciseCounts, unmapped, weeklyRunning,
    activityDays, monthWeeks, shiftMonth, liftJumps, oddRuns, unreadStrava, problems };
  if (node) { module.exports = api; return; }

  // ---------- drawing ----------
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  const metric = (label, value) => `<div><span>${label}</span><b>${esc(value)}</b></div>`;
  const rest = (title, body) => `<p class="rest empty"><b>${title}</b><br>${body}</p>`;
  const table = (head, rows) => `<table class="wraps"><thead><tr>${head.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${
    rows.map((r) => `<tr>${r.map((c) => `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;

  // A small chart. series: [{values, colour, says}] over the same x places; bars stand side by side, else one line.
  // Touching a place puts its words under the chart.
  function chart({ labels, series, bars, level, label }) {
    const W = 340, H = 180, LEFT = 30, RIGHT = 8, TOP = 8, BOTTOM = 20;
    const all = series.flatMap((s) => s.values).concat(level === undefined ? [] : [level]);
    let lo = bars ? 0 : Math.min(...all), hi = Math.max(...all);
    if (!bars) { const pad = Math.max((hi - lo) * 0.1, 2); /* 4 apart at least, so no two grid lines read the same */ lo -= pad; hi += pad; }
    if (bars) hi = Math.ceil(hi / 4) * 4; // whole numbers at the five grid lines
    hi = hi > lo ? hi : lo + 1;
    const n = labels.length, step = (W - LEFT - RIGHT) / n;
    const x = (i) => LEFT + step * (i + 0.5);
    const y = (v) => TOP + ((hi - v) / (hi - lo)) * (H - TOP - BOTTOM);
    let out = "";
    for (let k = 0; k <= 4; k++) {
      const v = lo + (k / 4) * (hi - lo);
      out += `<line x1="${LEFT}" x2="${W - RIGHT}" y1="${y(v)}" y2="${y(v)}" class="grid"/><text x="${LEFT - 4}" y="${y(v) + 3}" text-anchor="end">${Math.round(v)}</text>`;
    }
    const every = Math.ceil(n / 4);
    labels.forEach((l, i) => { if (i % every === 0) out += `<text x="${x(i)}" y="${H - 6}" text-anchor="middle">${esc(l)}</text>`; });
    if (level !== undefined) out += `<line x1="${LEFT}" x2="${W - RIGHT}" y1="${y(level)}" y2="${y(level)}" class="level"/>`;
    series.forEach((s, j) => {
      if (bars) {
        const w = (step * 0.8) / series.length;
        s.values.forEach((v, i) => { out += `<rect x="${(x(i) - step * 0.4 + j * w).toFixed(1)}" y="${y(v).toFixed(1)}" width="${w.toFixed(1)}" height="${(y(lo) - y(v)).toFixed(1)}" fill="${s.colour}"/>`; });
      } else {
        out += `<path d="${s.values.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join("")}" fill="none" stroke="${s.colour}" stroke-width="2"/>`;
        s.values.forEach((v, i) => { out += `<circle cx="${x(i).toFixed(1)}" cy="${y(v).toFixed(1)}" r="3" fill="${s.colour}"/>`; });
      }
    });
    labels.forEach((_, i) => {
      const says = series.map((s) => s.says(i)).join(" · ");
      out += `<rect class="spot" x="${x(i) - step / 2}" y="${TOP}" width="${step}" height="${H - TOP - BOTTOM}" data-say="${esc(says)}"><title>${esc(says)}</title></rect>`;
    });
    return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label)}">${out}</svg><p class="note said">Touch the chart to read a point.</p>`;
  }
  function touch(e) {
    const say = e.target.dataset?.say;
    if (say) e.target.closest(".card").querySelector(".said").textContent = say;
  }

  const PACE = "#5BB5E8", LONG = "#F29B4B", HR = "#F0624D";
  let past, runs, today, month, span = "12 weeks", muscle = "All muscles", exercise = "";

  // Material icons (Apache 2.0): fitness_center and directions_run, as in the app.
  const icon = (d) => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"/></svg>`;
  const GYM = `<span class="cal-gym">${icon("M20.57 14.86 22 13.43 20.57 12 17 15.57 8.43 7 12 3.43 10.57 2 9.14 3.43 7.71 2 5.57 4.14 4.14 2.71 2.71 4.14l1.43 1.43L2 7.71l1.43 1.43L2 10.57 3.43 12 7 8.43 15.57 17 12 20.57 13.43 22l1.43-1.43L16.29 22l2.14-2.14 1.43 1.43 1.43-1.43-1.43-1.43L22 16.29z")}</span>`;
  const RUN = `<span class="cal-run">${icon("M13.49 5.48c1.1 0 2-.9 2-2s-.9-2-2-2-2 .9-2 2 .9 2 2 2zm-3.6 13.9 1-4.4 2.1 2v6h2v-7.5l-2.1-2 .6-3c1.3 1.5 3.3 2.5 5.5 2.5v-2c-1.9 0-3.5-1-4.3-2.4l-1-1.6c-.4-.6-1-1-1.7-1-.3 0-.5.1-.8.1l-5.2 2.2v4.7h2v-3.4l1.8-.7-1.6 8.1-4.9-1-.4 2 7 1.4z")}</span>`;

  function drawCalendar() {
    const box = $("calendar");
    const days = activityDays(runs, past.sets);
    if (!Object.keys(days).length) { box.innerHTML = rest("Nothing to show", "Add runs or a Hevy export first."); return; }
    const lo = Object.keys(days).sort()[0].slice(0, 7), hi = today.slice(0, 7);
    month = month || hi;
    month = month < lo ? lo : month;
    month = month > hi ? hi : month;
    const weeks = monthWeeks(month);
    const inMonth = weeks.flat().filter(Boolean).map((d) => days[d]).filter(Boolean);
    const gymN = inMonth.filter((d) => d.gym).length, ran = inMonth.filter((d) => d.run_km !== null);
    const title = `${monthName(month + "-01")} ${month.slice(0, 4)}`;
    const names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
    const rows = weeks.map((week) => `<tr>${week.map((d, col) => {
      if (!d) return '<td class="cal-out"></td>';
      const a = days[d] || { run_km: null, gym: false };
      const said = [`${names[col]} ${d.slice(8)} ${monthName(d)}`];
      let icons = "";
      if (a.gym) { said.push("gym"); icons += GYM; }
      if (a.run_km !== null) { said.push(`ran ${pyFixed(a.run_km, 1)} km`); icons += RUN; }
      const cls = [icons && "cal-active", d === today && "cal-today", d > today && "cal-future"].filter(Boolean).join(" ");
      return `<td class="${cls}" aria-label="${said.join(", ")}" title="${said.join(", ")}"><span class="cal-num">${Number(d.slice(8))}</span><span class="cal-icons">${icons}</span></td>`;
    }).join("")}</tr>`).join("");
    box.innerHTML = `<div class="cal-nav"><button type="button" class="glass" data-step="-1"${month <= lo ? " disabled" : ""}>‹ Prev</button>
      <div class="cal-month">${title}</div><button type="button" class="glass" data-step="1"${month >= hi ? " disabled" : ""}>Next ›</button></div>
      <div class="cal-legend">${GYM}<span><b>${gymN}</b> gym day${gymN === 1 ? "" : "s"}</span>${RUN}<span><b>${ran.length}</b> run day${ran.length === 1 ? "" : "s"} · ${pyFixed(sum(ran.map((d) => d.run_km)), 1)} km</span></div>
      <table class="cal" aria-label="Training calendar for ${title}"><thead><tr>${names.map((n) => `<th scope="col" abbr="${n}">${n.slice(0, 3)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table>
      <p class="note said">Gym days come from Hevy, run days from your runs (walks are left out). The today box is outlined. Touch a day to see its distance.</p>`;
    box.querySelector("table").addEventListener("click", (e) => {
      const cell = e.target.closest("td[aria-label]");
      if (cell) box.querySelector(".said").textContent = cell.getAttribute("aria-label");
    });
    for (const b of box.querySelectorAll("[data-step]")) b.addEventListener("click", () => { month = shiftMonth(month, Number(b.dataset.step)); drawCalendar(); });
  }

  const option = (value, chosen, text = value) => `<option value="${esc(value)}"${value === chosen ? " selected" : ""}>${esc(text)}</option>`;
  const heading = (text) => `<h3 class="section-h">${esc(text)}</h3>`;

  function muscleHtml(sets) {
    let out = "";
    const weeks = muscleWeeks(sets, muscle);
    if (weeks.length) {
      out += `${heading(`${muscle}: sets per week`)}<div class="card">${chart({ labels: weeks.map((w) => dayMonth(w[0])), bars: true, label: `${muscle} sets per week`,
        series: [{ values: weeks.map((w) => w[1]), colour: PACE, says: (i) => `Week of ${dayMonth(weeks[i][0])}: ${weeks[i][1]} sets` }] })}</div>
        <p class="note">Helper sets count as half. The latest week may be unfinished.</p>`;
    }
    const index = strengthIndex(sets, muscle);
    out += heading(`${muscle}: strength trend`);
    if (!index.length) return out + '<p class="note">Not enough data yet: needs an exercise with an estimated 1RM in 3 or more workouts.</p>';
    const when = (m) => `${monthName(m + "-01").slice(0, 3)} ${m.slice(0, 4)}`;
    return out + `<div class="card">${chart({ labels: index.map((r) => when(r.month)), level: 100, label: `${muscle} strength trend`,
      series: [{ values: index.map((r) => r.score), colour: HR, says: (i) => `${when(index[i].month)}: ${pyFixed(index[i].score, 0)} · ${index[i].exercises} exercises` }] })}</div>
      <p class="note">100 is your usual level for each exercise.</p>
      <details class="all-weeks"><summary class="glass">How this works</summary><p class="card">Different gym machines add noise, so look at the direction over several months. The latest month may be unfinished.</p></details>`;
  }

  function exerciseHtml(sets, name) {
    const main = Object.keys(MUSCLES).find((m) => MUSCLES[m].includes(name));
    const helpers = HELPERS.filter(([, names]) => names.includes(name)).flatMap(([muscles]) => muscles);
    let out = main ? `<p class="note">Main muscle: ${main}${helpers.length ? ` · helpers: ${helpers.join(", ")}` : ""}</p>` : "";
    const done = liftSessions(sets, name);
    if (!done.length) return out + rest("Warm-ups only", "There are no working sets for this exercise.");
    const best = bestFigure(done);
    if (!best) out += '<p class="note">No weight or reps recorded for this exercise.</p>';
    else {
      const { values, unit } = best, last = values.at(-1);
      out += `<div class="metrics two">${metric(`Latest (${dayMonth(last[0])})`, `${pyFixed(last[1], 1)} ${unit}`)}${metric("Best ever", `${pyFixed(max(values.map((v) => v[1])), 1)} ${unit}`)}</div>
        ${heading(best.title)}<div class="card">${chart({ labels: values.map((v) => dayMonth(v[0])), label: `${best.title} over time`,
          series: [{ values: values.map((v) => v[1]), colour: PACE, says: (i) => `${dayMonthYear(values[i][0])}: ${pyFixed(values[i][1], 1)} ${unit}` }] })}</div>`;
      if (best.col === "est_1rm") {
        out += `<p class="note">Epley estimate from sets of 12 reps or fewer.</p>
          <details class="all-weeks"><summary class="glass">How this works</summary><p class="card">Body weight is not included. Estimates are good to roughly 5–10% for sets of 10 or fewer reps and rougher above that, so watch the trend, not single points.</p></details>`;
      }
    }
    const lastFive = new Set(done.slice(-5).map((d) => d.start_time));
    const recent = sets.filter((s) => s.exercise_title === name && lastFive.has(s.start_time))
      .sort((a, b) => (a.start_time < b.start_time ? 1 : a.start_time > b.start_time ? -1 : a.set_index - b.set_index));
    const dash = (v) => (v === null ? "—" : v);
    return out + heading("Last 5 workouts") + `<div class="card scroll">${table(["Date", "Set", "kg", "Reps"], recent.map((s) => [dayMonthYear(s.start_time), s.set_type, dash(s.weight_kg), dash(s.reps)]))}</div>`;
  }

  function drawLifts() {
    const box = $("lifts"), sets = past.sets;
    if (!sets || !sets.length) { box.innerHTML = rest("No lifting data", "Your Hevy workouts are not in the history yet."); return; }
    const counts = exerciseCounts(sets), fresh = unmapped(sets);
    const last = sets.map((s) => s.start_time).sort().at(-1);
    let names = counts.map((c) => c[0]), body = "";
    if (muscle === "Unmapped") {
      body = '<p class="note">These exercises are not in a muscle group yet, so they are counted as \'Unmapped\'.</p>';
      names = names.filter((n) => fresh.includes(n));
    } else if (muscle !== "All muscles") {
      body = muscleHtml(sets);
      names = names.filter((n) => MUSCLES[muscle].includes(n));
      if (names.length) body += heading("One exercise");
    }
    if (!names.includes(exercise)) exercise = names[0] || "";
    if (names.length) {
      const count = new Map(counts);
      body += `<label class="field">Exercise<select id="exercise">${names.map((n) => option(n, exercise, `${n} · ${count.get(n)} workouts`)).join("")}</select></label>${exerciseHtml(sets, exercise)}`;
    }
    box.innerHTML = `<div class="metrics">${metric("Workouts", new Set(sets.map((s) => s.start_time)).size)}${metric("Exercises", counts.length)}${metric("Last workout", dayMonth(last))}</div>
      <label class="field">Muscle group<select id="muscle">${["All muscles", ...Object.keys(MUSCLES), ...(fresh.length ? ["Unmapped"] : [])].map((m) => option(m, muscle)).join("")}</select></label>${body}`;
    $("muscle").addEventListener("change", (e) => { muscle = e.target.value; drawLifts(); $("muscle").focus(); });
    $("exercise")?.addEventListener("change", (e) => { exercise = e.target.value; drawLifts(); $("exercise").focus(); });
  }

  function drawWeekly() {
    const box = $("weekly"), table = weeklyRunning(runs);
    if (!table.length) { box.innerHTML = rest("No running yet", "Your runs will show here."); return; }
    const shown = span === "All" ? table : table.slice(-Number(span.split(" ")[0]));
    const says = (col, name) => (i) => `${name} ${pyFixed(shown[i][col], 1)} km`;
    box.innerHTML = `<div class="parts">${["12 weeks", "26 weeks", "All"].map((s) => `<button type="button" class="glass" data-span="${s}" aria-pressed="${s === span}">${s}</button>`).join("")}</div>
      <div class="card"><div class="key"><span style="color:${PACE}">■ Weekly km</span><span style="color:${LONG}">■ Long run km</span></div>${chart({
        labels: shown.map((w) => dayMonth(w[0])), bars: true, label: "Weekly and long run km",
        series: [{ values: shown.map((w) => w[1]), colour: PACE, says: (i) => `Week of ${dayMonth(shown[i][0])}: ${says(1, "all")(i)}` },
          { values: shown.map((w) => w[2]), colour: LONG, says: says(2, "longest") }] })}</div>
      <p class="note">Weeks start on Monday. The latest week may be unfinished.</p>`;
    for (const b of box.querySelectorAll("[data-span]")) b.addEventListener("click", () => { span = b.dataset.span; drawWeekly(); });
  }

  const failed = (e) => (location.protocol === "file:"
    ? '<p class="rest">This cannot load when the page is opened on its own. Close it, then double-click <b>Open Running Lab</b> in the web folder.</p>'
    : `<p class="rest">This could not be loaded: ${esc(e.message)}.</p>`);

  let loading = null;
  const load = () => (loading ||= (async () => {
    const [history, saved] = await Promise.all([Runs.history(), Runs.loadRuns()]);
    return { history, saved };
  })().catch((e) => { loading = null; throw e; }));

  // The Training tab's calendar, lifts and weekly chart (Runs.open draws the run list below them).
  async function open(day) {
    today = day;
    try {
      const { history, saved } = await load();
      past = history;
      runs = Runs.groupMixed(Runs.combineRuns(history.runs, saved));
    } catch (e) {
      for (const id of ["calendar", "lifts", "weekly"]) $(id).innerHTML = failed(e);
      return;
    }
    drawCalendar();
    drawLifts();
    drawWeekly();
  }

  async function openProblems() {
    const box = $("problems");
    try {
      const { history, saved } = await load();
      box.innerHTML = problems(history, saved).map((p) => `${heading(`${p.title} (${p.rows.length})`)}<p class="note">${p.note}</p>${
        p.rows.length ? `<div class="card scroll tall">${table(p.head, p.rows)}</div>` : ""}`).join("");
    } catch (e) {
      box.innerHTML = failed(e);
    }
  }

  if (!node) for (const id of ["lifts", "weekly"]) $(id).addEventListener("pointerdown", touch);
  window.Training = { ...api, open, openProblems };
})();
