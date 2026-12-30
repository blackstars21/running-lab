// The More tab: add watch files, settings, stored runs, backup and calibration. The words and choices follow
// app.py's render_add_data, render_settings, render_stored_runs, render_backup and render_calibrate.
// With made-up data everything saved stays in this browser; with real data it goes to GitHub (store.js).
"use strict";
(function () {
  const $ = (id) => document.getElementById(id);
  const DATA = "sample/ian/";
  const RUNNING = ["running", "run", "trail_running", "treadmill_running", "walking", "generic", ""];
  const CURVES = {
    1: "Smart Linear: within-run slope + recency-weighted baseline (recommended)",
    2: "Quadratic: curves upward near threshold",
    3: "Isotonic: shape-free and monotonic (needs lots of data)",
    4: "Linear + Cardiac Drift: speed and time-in-run",
  };
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  const fixed = (v, places) => Runs.pyFixed(v, places);
  const today = () => Race.todayInSingapore();

  const HERE = window.REAL ? "" : " in this browser";
  let data = null; // {meta, stored, settings, cal}

  async function get(name, fallback) {
    const res = await Store.fetch(DATA + name, { cache: "no-store" });
    if (res.status === 404) return fallback;
    if (!res.ok) throw new Error(`${name} could not be read`);
    return res.json();
  }
  const readRun = async (id) => {
    const res = await Store.fetch(DATA + "runs/" + encodeURIComponent(id) + ".parquet", { cache: "no-store" });
    if (!res.ok) throw new Error("the run file is missing");
    return new Uint8Array(await res.arrayBuffer());
  };

  async function load() {
    const [meta, stored, saved, cal] = await Promise.all([Runs.loadRuns(), get("runs_meta.json", []), get("user_settings.json", {}), get("calibration.json", [])]);
    const settings = { ...Model.DEFAULTS };
    for (const k of Object.keys(settings)) if (k in saved) settings[k] = saved[k];
    return { meta, stored, settings, cal: Array.isArray(cal) ? cal : [] };
  }

  // Saving reloads the page, so every tab reads the new figures. The message is shown after it.
  function done(...messages) {
    sessionStorage.setItem("flash", JSON.stringify([...messages, Store.said].filter(Boolean)));
    location.reload();
  }

  // ---------- add data ----------
  async function weatherFor(m) {
    try {
      const start = new Date(m.start_time_utc), end = new Date(start.getTime() + m.duration_sec * 1000);
      const old = Math.floor((Date.now() - start) / 86400000) > 30;
      const base = old ? "https://archive-api.open-meteo.com/v1/archive" : "https://api.open-meteo.com/v1/forecast";
      const day = (d) => d.toISOString().slice(0, 10);
      const res = await fetch(`${base}?latitude=${Number(m.start_lat.toFixed(3))}&longitude=${Number(m.start_lon.toFixed(3))}&hourly=temperature_2m,relative_humidity_2m,dew_point_2m&start_date=${day(start)}&end_date=${day(end)}&timezone=UTC`,
        { signal: AbortSignal.timeout(8000) });
      if (!res.ok) return null;
      const h = (await res.json()).hourly || {};
      const rows = (h.time || []).map((t, i) => ({ t: Date.parse(t + "Z"), temp: h.temperature_2m[i], rh: h.relative_humidity_2m[i], dew: h.dew_point_2m[i] }))
        .filter((r) => [r.temp, r.rh, r.dew].every((v) => typeof v === "number"));
      if (!rows.length) return null;
      const hour = 3600000;
      let win = rows.filter((r) => r.t >= Math.floor(start / hour) * hour && r.t <= Math.ceil(end / hour) * hour);
      if (!win.length) win = [rows.reduce((a, b) => (Math.abs(b.t - start) < Math.abs(a.t - start) ? b : a))];
      const avg = (k, places) => Number(fixed(win.reduce((a, r) => a + r[k], 0) / win.length, places));
      return { temp_c: avg("temp", 1), rh_pct: avg("rh", 0), dew_c: avg("dew", 1), source: "Open-Meteo" };
    } catch {
      return null;
    }
  }

  // The history database as it is now, or null if there is none yet. Any other trouble stops the import.
  async function historyBytes() {
    const res = await Store.fetch(DATA + "history.db", { cache: "no-store" });
    if (res.status === 404) return null;
    if (!res.ok) throw new Error("the history already stored could not be opened");
    return new Uint8Array(await res.arrayBuffer());
  }

  async function addFiles(files, withWeather) {
    const existing = [...data.meta], items = [], dups = [], errors = [], odd = [], imported = [];
    const status = $("add-status");
    for (const file of files) {
      status.textContent = `Reading ${file.name}…`;
      const kind = /\.(csv|zip)$/i.exec(file.name)?.[1].toLowerCase();
      if (kind) { // Hevy and Strava go into the history, one file at a time: all of a file or none of it
        try {
          const old = await historyBytes();
          const result = kind === "csv"
            ? Imports.hevy(old, new Uint8Array(await file.arrayBuffer()))
            : await Imports.strava(old, file, (text) => { status.textContent = `${file.name}: ${text}`; });
          status.textContent = "Saving…";
          await Store.saveHistory(result.bytes);
          imported.push(result.message);
        } catch (e) {
          errors.push(`${file.name}: ${e.message}`);
        }
        continue;
      }
      if (!/\.(fit|tcx|gpx)(\.gz)?$/i.test(file.name)) {
        errors.push(`${file.name}: not a watch file, a Hevy .csv or a Strava .zip`);
        continue;
      }
      try {
        const run = await Files.parseWorkout(new Uint8Array(await file.arrayBuffer()), file.name);
        const m = run.meta, dup = Runs.findDuplicate(m, existing);
        if (dup) { dups.push(`${file.name} (same as ${dup.file_name})`); continue; }
        if (!RUNNING.includes(m.sport)) odd.push(`${file.name} (${m.sport})`);
        if (withWeather && !m.is_indoor && m.start_lat !== null) {
          status.textContent = `Fetching weather for ${file.name}…`;
          m.weather = await weatherFor(m);
        }
        items.push({ meta: m, bytes: Files.writeParquet(run.columns) });
        existing.push(m);
      } catch (e) {
        errors.push(`${file.name}: ${e.message}`);
      }
    }
    if (items.length) {
      status.textContent = "Saving…";
      try {
        await Store.addRuns(items);
      } catch (e) {
        errors.push(`Not saved: ${e.message}`);
        items.length = 0;
      }
    }
    done(...imported,
      imported.length && `Saved${HERE}.`,
      items.length ? `Added ${items.length} run(s), saved${HERE}.` : !imported.length && "Nothing new to add.",
      dups.length && "Skipped duplicates: " + dups.join(", "),
      odd.length && "Not tagged as running (check these are runs): " + odd.join(", "),
      ...errors);
  }

  function drawAdd() {
    $("add").innerHTML = `<div class="card">
      <label class="field">Watch files (.fit, .tcx, .gpx), a Hevy .csv or a Strava .zip<input type="file" id="add-files" multiple></label>
      <label class="tick"><input type="checkbox" id="add-wx" checked> Fetch weather for outdoor runs</label>
      <p class="note">Anything already stored is skipped. A Strava export can take a few minutes: keep this page open.</p>
      <p id="add-status" class="note" role="status"></p></div>`;
    $("add-files").addEventListener("change", (e) => {
      const files = [...e.target.files];
      if (!files.length) return;
      e.target.disabled = true;
      addFiles(files, $("add-wx").checked);
    });
  }

  // ---------- settings ----------
  function drawSettings() {
    const s = data.settings;
    const observed = Math.max(0, ...data.meta.map((m) => m.max_hr || 0));
    const numberBox = (id, label, value, min, max, step = 1, hint = "") =>
      `<label class="field">${label}<input type="number" inputmode="numeric" id="${id}" value="${esc(value)}" min="${min}" max="${max}" step="${step}" required>${hint ? `<small>${hint}</small>` : ""}</label>`;
    const choice = (id, label, value, options) =>
      `<label class="field">${label}<select id="${id}">${options.map(([v, text]) => `<option value="${v}"${v === value ? " selected" : ""}>${esc(text)}</option>`).join("")}</select></label>`;
    const tick = (id, label, on) => `<label class="tick"><input type="checkbox" id="${id}"${on ? " checked" : ""}> ${label}</label>`;
    const halves = [7, 14, 21, 42, 90];
    const bins = [[1, "Raw points"], ...[10, 15, 30].map((v) => [v, `${v} s median`])];
    $("settings").innerHTML = `<form class="card" id="settings-form">
      <div class="pair">${numberBox("s-max", "Max HR", Math.trunc(s.hr_max), 140, 230, 1, observed ? `Highest in your uploads: ${observed} bpm` : "")}
        ${numberBox("s-rest", "Resting HR", Math.trunc(s.hr_rest), 30, 100, 1, "Lowest when calm, such as on waking")}</div>
      <div class="pair">${choice("s-half", "Fitness memory (half-life)", halves.includes(s.half_life_days) ? s.half_life_days : 21, halves.map((d) => [d, `${d} days`]))}
        ${numberBox("s-heat", "Heat offset (+bpm)", s.manual_heat_offset_bpm, 0, 25, 1, "Used only when calibration lacks indoor or outdoor stages")}</div>
      <details><summary class="glass">Advanced settings</summary>
        <div class="pair">${numberBox("s-cm", "GPS cutoff (min)", Math.floor(s.cutoff_pace_sec / 60), 4, 12)}${numberBox("s-cs", "GPS cutoff (sec)", s.cutoff_pace_sec % 60, 0, 55)}</div>
        <div class="pair">${numberBox("s-lag", "Cardiac lag (s)", Math.trunc(s.hr_lag_sec), 0, 60)}${choice("s-bin", "Steady-state bins", bins.some((b) => b[0] === Number(s.bin_sec)) ? Number(s.bin_sec) : 15, bins)}</div>
        ${choice("s-order", "Curve family", Number(s.model_order), Object.entries(CURVES).map(([v, text]) => [Number(v), text]))}
        ${numberBox("s-cad", "Min cadence (spm)", Math.trunc(s.min_cadence_spm), 0, 170)}
        ${tick("s-settled", "Down-weight warm-up ramp", s.weight_settled)}
        ${tick("s-drop", "Reject GPS speed dropouts", s.filter_dropouts)}
        ${tick("s-hills", "Exclude hills (&gt;5% grade)", s.exclude_hills)}
      </details>
      <p class="error" id="settings-error" role="alert"></p>
      <button class="glass primary">Save settings</button></form>`;
    $("settings-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const v = (id) => Number($(id).value);
      const next = {
        ...s, hr_max: Math.trunc(v("s-max")), hr_rest: Math.trunc(v("s-rest")), half_life_days: v("s-half"), manual_heat_offset_bpm: v("s-heat"),
        cutoff_pace_sec: Math.trunc(v("s-cm") * 60 + v("s-cs")), hr_lag_sec: Math.trunc(v("s-lag")), bin_sec: v("s-bin"), model_order: v("s-order"),
        min_cadence_spm: Math.trunc(v("s-cad")), weight_settled: $("s-settled").checked, filter_dropouts: $("s-drop").checked, exclude_hills: $("s-hills").checked,
      };
      if (next.hr_rest >= next.hr_max - 40) { $("settings-error").textContent = "Resting HR must be at least 40 bpm below max HR."; return; }
      try {
        await Store.saveSettings(next);
        done(`Settings saved${HERE}.`);
      } catch (err) {
        $("settings-error").textContent = `Not saved: ${err.message}.`;
      }
    });
  }

  // ---------- stored runs ----------
  async function usable(m) {
    try {
      const rows = Model.processRun(Parquet.read(await readRun(m.run_id)), data.settings, m.treadmill_kmh);
      return Math.min(100, ((rows.length * Math.max(Math.trunc(data.settings.bin_sec), 1)) / Math.max(m.duration_sec, 1)) * 100);
    } catch {
      return null;
    }
  }

  function drawStored() {
    const box = $("stored"), meta = data.meta;
    if (!meta.length) { box.innerHTML = '<p class="rest">No runs stored. Add watch files under Add data.</p>'; return; }
    const missing = meta.filter((m) => !m.is_indoor && !m.weather && m.start_lat !== null && m.start_lat !== undefined);
    box.innerHTML = `<p class="note">${meta.length} runs. Usable is the share of a run that passed the steady-state filters.</p>
      <div class="card scroll tall"><table><thead><tr><th>Delete</th><th>Date</th><th>km</th><th>Time</th><th>HR avg/max</th><th>Dew °C</th><th>Usable</th><th>File</th></tr></thead><tbody>${[...meta].reverse().map((m) =>
        `<tr><td><input type="checkbox" value="${esc(m.run_id)}" aria-label="Delete the run of ${esc(m.run_date)}"></td><td>${esc(m.run_date)} ${m.is_indoor ? "(indoor)" : ""}</td><td>${(m.distance_m / 1000).toFixed(2)}</td><td>${Runs.hmsStr(m.duration_sec)}</td><td>${esc(m.avg_hr || "—")} / ${esc(m.max_hr || "—")}</td><td>${typeof m.weather?.dew_c === "number" ? m.weather.dew_c.toFixed(1) : "—"}</td><td data-use="${esc(m.run_id)}">…</td><td>${esc(m.file_name)}</td></tr>`).join("")}</tbody></table></div>
      <div class="parts"><button type="button" class="glass danger" id="del" disabled>Delete selected</button>
        <button type="button" class="glass" id="wx"${missing.length ? "" : " disabled"}>Fill missing weather (${missing.length})</button></div>
      <p class="note" id="stored-status" role="status"></p>`;
    const picked = () => [...box.querySelectorAll("input:checked")].map((c) => c.value);
    box.querySelector("tbody").addEventListener("change", () => {
      const n = picked().length;
      $("del").disabled = !n;
      $("del").textContent = n ? `Delete ${n} run(s)` : "Delete selected";
    });
    $("del").addEventListener("click", async () => {
      const ids = picked();
      if (!confirm(window.REAL ? `Delete ${ids.length} run(s) for good? They are removed from your saved data, for both apps.`
        : `Delete ${ids.length} run(s) from this browser? The files in the current app are not touched.`)) return;
      try {
        await Store.deleteRuns(ids);
        done(`Deleted ${ids.length} run(s).`);
      } catch (e) {
        $("stored-status").textContent = `Not deleted: ${e.message}.`;
      }
    });
    $("wx").addEventListener("click", async () => {
      $("wx").disabled = true;
      const updates = {};
      const todo = missing.slice(0, 40);
      for (const [i, m] of todo.entries()) {
        $("stored-status").textContent = `Fetching weather ${i + 1} of ${todo.length}…`;
        const weather = await weatherFor(m);
        if (weather) updates[m.run_id] = { weather };
      }
      const n = Object.keys(updates).length;
      try {
        if (n) await Store.updateMeta(updates);
      } catch (e) {
        $("stored-status").textContent = `Not saved: ${e.message}.`;
        return;
      }
      done(n ? `Weather added to ${n} run(s).` : "Weather service unreachable. Try again later.");
    });
    (async () => {
      for (const m of meta) {
        const share = await usable(m), cell = box.querySelector(`[data-use="${CSS.escape(m.run_id)}"]`);
        if (cell) cell.textContent = share === null ? "—" : `${fixed(share, 0)}%`;
      }
    })();
  }

  // ---------- backup ----------
  async function backupZip() {
    const files = [], tables = [];
    for (const m of data.meta) {
      const bytes = await readRun(m.run_id);
      files.push([`runs/${m.run_id}.parquet`, bytes]);
      tables.push(Parquet.read(bytes));
    }
    const text = (v) => new TextEncoder().encode(Files.json(v));
    files.unshift(["trackpoints.parquet", Files.writeParquet(Files.stack(tables))]);
    files.push(["runs_meta.json", text(data.stored)], ["user_settings.json", text(data.settings)], ["calibration.json", text(data.cal)]);
    return Files.zip(files);
  }

  function download(bytes, type, name) {
    const url = URL.createObjectURL(new Blob([bytes], { type }));
    Object.assign(document.createElement("a"), { href: url, download: name }).click();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
  }

  function drawBackup() {
    const box = $("backup");
    box.innerHTML = `<button type="button" class="glass wide" id="bk"${data.meta.length ? "" : " disabled"}>Download backup (parquet + JSON)</button>
      <p class="note" id="bk-status" role="status">Every run, the run list, settings and calibration stages in one zip. Log entries are not in it.</p>
      <button type="button" class="glass wide" id="bk-history">Download history (my-data.db)</button>
      <p class="note" id="bk-history-status" role="status">Imported Strava runs and Hevy workouts, in the file the current app reads. ${window.REAL ? "" : "Don't put it over your own my-data.db: this page is showing made-up data."}</p>`;
    $("bk-history").addEventListener("click", async () => {
      try {
        const bytes = await historyBytes();
        if (!bytes) throw new Error("nothing has been imported");
        download(bytes, "application/vnd.sqlite3", "my-data.db");
      } catch (e) {
        $("bk-history-status").textContent = `The history could not be downloaded: ${e.message}.`;
      }
    });
    $("bk").addEventListener("click", async () => {
      $("bk").disabled = true;
      try {
        download(await backupZip(), "application/zip", "ian_hr_pace_backup.zip");
      } catch (e) {
        $("bk-status").textContent = `The backup could not be made: ${e.message}.`;
      }
      $("bk").disabled = false;
    });
  }

  // ---------- calibration ----------
  const inRange = (p) => p.speed_kmh >= 4 && p.speed_kmh <= 24 && p.hr >= 70 && p.hr <= 225;

  async function saveStages(points, message) {
    try {
      await Store.saveCalibration(points);
      done(message);
    } catch (e) {
      done(`Not saved: ${e.message}.`);
    }
  }

  function curveChart(cal) {
    const W = 340, H = 220, L = 30, R = 8, T = 8, B = 30;
    const slope = cal.coeffs[0];
    const lo = Math.max(6.5, cal.v_min - 0.8), hi = Math.min(19, cal.v_max + 0.8);
    const pts = data.cal.map((p) => ({ v: Number(p.speed_kmh), hr: Number(p.hr), env: p.env })).filter((p) => p.v > 0 && p.hr > 0);
    const hrs = [...pts.map((p) => p.hr), cal.b0_indoor + slope * lo, cal.b0_outdoor + slope * hi];
    const bottom = Math.floor(Math.min(...hrs) / 10) * 10, top = Math.ceil(Math.max(...hrs) / 10) * 10;
    // drawn against pace, faster to the right, like the app's chart
    const slow = 60 / lo, fast = 60 / hi;
    const x = (v) => L + ((slow - 60 / v) / (slow - fast)) * (W - L - R);
    const y = (hr) => T + ((top - hr) / (top - bottom || 1)) * (H - T - B);
    let out = "";
    for (let k = 0; k <= 4; k++) {
      const hr = bottom + (k / 4) * (top - bottom);
      out += `<line x1="${L}" x2="${W - R}" y1="${y(hr)}" y2="${y(hr)}" class="grid"/><text x="${L - 4}" y="${y(hr) + 3}" text-anchor="end">${Math.round(hr)}</text>`;
    }
    for (let v = Math.ceil(lo); v <= Math.floor(hi); v += 1) out += `<text x="${x(v)}" y="${H - 16}" text-anchor="middle">${Runs.paceStr(3600 / v)}</text>`;
    out += `<text x="${(W + L) / 2}" y="${H - 3}" text-anchor="middle">Pace (min/km), faster →</text>`;
    for (const [env, colour, base] of [["Indoor", "#5BB5E8", cal.b0_indoor], ["Outdoor", "#F29B4B", cal.b0_outdoor]]) {
      const path = Array.from({ length: 40 }, (_, i) => lo + (i / 39) * (hi - lo)).map((v, i) => `${i ? "L" : "M"}${x(v).toFixed(1)} ${y(base + slope * v).toFixed(1)}`).join("");
      const dashed = env === "Outdoor" && !cal.heat_empirical;
      out += `<path d="${path}" fill="none" stroke="${colour}" stroke-width="1.8"${dashed ? ' stroke-dasharray="5 4"' : ""}/>`;
      out += pts.filter((p) => p.env === env).map((p) => `<circle cx="${x(p.v).toFixed(1)}" cy="${y(p.hr).toFixed(1)}" r="4" fill="${colour}"><title>${env}: ${Runs.paceStr(3600 / p.v)} /km, ${Math.round(p.hr)} bpm</title></circle>`).join("");
    }
    return `<div class="card"><div class="key"><span style="color:#5BB5E8">Indoor</span><span style="color:#F29B4B">Outdoor</span></div><svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Settled heart rate against pace, indoor and outdoor">${out}</svg></div>`;
  }

  function stageRow(p) {
    const env = ["Indoor", "Outdoor"].map((e) => `<option${e === p.env ? " selected" : ""}>${e}</option>`).join("");
    return `<div class="card stage">
      <label class="field">Date<input type="date" data-f="date" value="${esc(p.date ?? "")}"></label>
      <label class="field">Env<select data-f="env">${env}</select></label>
      <label class="field">km/h<input type="number" data-f="speed_kmh" min="4" max="24" step="any" value="${esc(p.speed_kmh ?? "")}"></label>
      <label class="field">HR<input type="number" data-f="hr" min="70" max="225" step="any" value="${esc(p.hr ?? "")}"></label>
      <label class="field grow">Note<input type="text" data-f="note" value="${esc(p.note ?? "")}"></label>
      <button type="button" class="glass" data-drop>Remove</button></div>`;
  }

  function drawCalibrate() {
    const box = $("calibrate"), cal = data.cal;
    const fit = Model.fitCalibrationModel(cal, "Outdoor", Number(data.settings.manual_heat_offset_bpm));
    const count = (env) => cal.filter((p) => p.env === env).length;
    box.innerHTML = `<p class="note">Hold a locked speed for 5-minute stages so your heart rate settles.</p>
      <details${cal.length ? "" : " open"}><summary class="glass">How to run a 25-minute calibration</summary><div class="card">
        <p><b>Rule #1:</b> hold a steady pace and let HR settle. Never chase a heart-rate number.</p>
        <p>1. <b>Treadmill, 1% incline, air-con:</b> 5 min easy, then 4 × 5 min stages back-to-back (e.g. 9.5 → 10.5 → 11.5 → 12.5 km/h).</p>
        <p>2. <b>400 m track, evening:</b> 5 min easy, then 3 × 5 min stages (e.g. 6:00, 5:15, 4:50 /km = 2:24, 2:06, 1:56 per lap).</p>
        <p>3. <b>Add the run → extract below →</b> type the exact treadmill or lap speeds into Verified km/h → Add.</p>
        <p class="note">Do both sessions within about 2 weeks so fitness is comparable. Then the gap between the lines is the effect of the heat.</p></div></details>
      ${fit ? `<div class="metrics two"><div><span>Stages</span><b>${fit.n}</b></div><div><span>Indoor / outdoor</span><b>${count("Indoor")} / ${count("Outdoor")}</b></div></div>${curveChart(fit)}` : ""}
      <details id="extract"${cal.length < 2 && data.meta.length ? " open" : ""}><summary class="glass">Extract stages from an uploaded run</summary><div class="card" id="extract-body"></div></details>
      <h3 class="section-h">Saved calibration stages</h3>
      <div id="stage-list">${cal.map(stageRow).join("") || '<p class="rest" id="no-stages">No stages saved yet.</p>'}</div>
      <p class="error" id="cal-error" role="alert"></p>
      <div class="parts"><button type="button" class="glass" id="stage-new">Add a stage by hand</button>
        <button type="button" class="glass danger" id="stage-clear"${cal.length ? "" : " disabled"}>Clear all</button></div>
      <button type="button" class="glass primary" id="stage-save">Save changes</button>`;

    const list = $("stage-list");
    $("stage-new").addEventListener("click", () => {
      $("no-stages")?.remove();
      list.insertAdjacentHTML("beforeend", stageRow({ date: today(), env: "Indoor", note: "Manual entry" }));
      list.lastElementChild.querySelector('[data-f="speed_kmh"]').focus();
    });
    list.addEventListener("click", (e) => e.target.closest("[data-drop]")?.closest(".stage").remove());
    $("stage-save").addEventListener("click", () => {
      const points = [];
      for (const row of list.querySelectorAll(".stage")) {
        const v = Object.fromEntries([...row.querySelectorAll("[data-f]")].map((f) => [f.dataset.f, f.value.trim()]));
        const p = { speed_kmh: Number(v.speed_kmh), hr: Number(v.hr) };
        if (!v.speed_kmh && !v.hr) continue; // an empty new row
        if (!inRange(p)) { $("cal-error").textContent = "Each stage needs a speed from 4 to 24 km/h and a heart rate from 70 to 225."; return; }
        points.push(Files.calPoint(v.date || today(), v.env, p.speed_kmh, p.hr, v.note));
      }
      saveStages(points, `Calibration stages saved${HERE}.`);
    });
    $("stage-clear").addEventListener("click", () => {
      if (confirm("Delete every calibration stage?")) saveStages([], "Calibration stages cleared.");
    });
    drawExtract();
  }

  function drawExtract() {
    const box = $("extract-body");
    if (!data.meta.length) { box.innerHTML = '<p class="note">Add your step-test run first, under Add data.</p>'; return; }
    const runs = [...data.meta].reverse();
    const field = (id, label, value, min, max, step) => `<label class="field">${label}<input type="number" id="${id}" value="${value}" min="${min}" max="${max}" step="${step}"></label>`;
    box.innerHTML = `<label class="field">Step-test run<select id="x-run">${runs.map((m, i) => `<option value="${i}">${esc(`${m.run_date} · ${fixed(m.distance_m / 1000, 2)} km · ${m.is_indoor ? "indoor" : "outdoor"} · ${m.file_name}`)}</option>`).join("")}</select></label>
      <div class="pair">${field("x-wu", "Warm-up (min)", 5, 0, 30, 0.5)}${field("x-len", "Stage length (min)", 5, 2, 15, 0.5)}</div>
      <div class="pair">${field("x-n", "Stages", 4, 1, 8, 1)}${field("x-trim", "Ignore first (min/stage)", 2, 0.5, 5, 0.5)}</div>
      <label class="field">Environment<select id="x-env"><option>Indoor</option><option>Outdoor</option></select></label>
      <div id="x-out"></div>`;
    let asked = 0, readings = null, run = null;

    const draw = () => {
      const out = $("x-out"), limit = (id) => { const el = $(id); return Math.min(Math.max(Number(el.value) || Number(el.min), Number(el.min)), Number(el.max)); };
      const found = Files.stages(readings, { warmup: limit("x-wu"), count: Math.trunc(limit("x-n")), length: limit("x-len"), trim: limit("x-trim") });
      if (!found.length) { out.innerHTML = '<p class="note warn">No data fell inside those windows. Check the warm-up and stage length.</p>'; return; }
      out.innerHTML = `${windowsChart(readings, found)}
        <p class="note">Green windows are settled (HR drift of 1 bpm a minute or less); amber ones are still climbing, so consider a longer stage or a later window.
          Set <b>Verified km/h</b> to your treadmill or track speed.</p>
        ${found.map((s, i) => `<div class="stage found" data-i="${i}">
          <label class="tick grow"><input type="checkbox" data-f="use" checked> ${s.label}</label>
          <p class="note grow">Watch ${s.speed.toFixed(2)} km/h · drift ${s.drift === null ? "unknown" : (s.drift >= 0 ? "+" : "") + s.drift.toFixed(2) + " bpm/min"}</p>
          <label class="field">Verified km/h<input type="number" data-f="speed" min="4" max="24" step="any" value="${s.speed}"></label>
          <label class="field">Settled HR<input type="number" data-f="hr" min="70" max="225" step="any" value="${s.hr}"></label></div>`).join("")}
        <p class="error" id="x-error" role="alert"></p>
        <button type="button" class="glass primary" id="x-add">Add checked stages</button>`;
      $("x-add").addEventListener("click", () => {
        const added = [];
        for (const row of out.querySelectorAll(".found")) {
          const f = (name) => row.querySelector(`[data-f="${name}"]`);
          if (!f("use").checked) continue;
          const p = { speed_kmh: Number(f("speed").value), hr: Number(f("hr").value) };
          if (!inRange(p)) { $("x-error").textContent = "Each stage needs a speed from 4 to 24 km/h and a heart rate from 70 to 225."; return; }
          added.push(Files.calPoint(run.run_date, $("x-env").value, p.speed_kmh, p.hr, `${found[Number(row.dataset.i)].label} · ${run.file_name}`));
        }
        saveStages([...data.cal, ...added], `Added ${added.length} stage(s), saved${HERE}.`);
      });
    };

    const choose = async () => {
      const mine = ++asked;
      const picked = runs[Number($("x-run").value)];
      $("x-env").value = picked.is_indoor ? "Indoor" : "Outdoor";
      $("x-out").innerHTML = '<p class="note">Opening the run…</p>';
      try {
        const got = Runs.points(await readRun(picked.run_id));
        if (mine !== asked) return;
        [readings, run] = [got, picked];
        draw();
      } catch (e) {
        if (mine === asked) $("x-out").innerHTML = `<p class="note warn">This run could not be read: ${esc(e.message)}.</p>`;
      }
    };
    $("x-run").addEventListener("change", choose);
    for (const id of ["x-wu", "x-len", "x-n", "x-trim"]) $(id).addEventListener("change", () => { if (readings) draw(); });
    choose();
  }

  // Heart rate over the run, with the windows that are measured.
  function windowsChart(g, found) {
    const W = 340, H = 150, L = 30, R = 6, T = 14, B = 20;
    const minutes = g.elapsed_sec.map((s) => s / 60), end = Math.max(...minutes.filter(Number.isFinite), ...found.map((s) => s.to), 1);
    const hrs = g.hr.filter(Number.isFinite);
    const lo = Math.floor(Math.min(...hrs) / 10) * 10, hi = Math.max(Math.ceil(Math.max(...hrs) / 10) * 10, lo + 10);
    const x = (t) => L + (t / end) * (W - L - R), y = (hr) => T + ((hi - hr) / (hi - lo)) * (H - T - B);
    let out = found.map((s) => `<rect x="${x(s.from)}" y="${T}" width="${Math.max(x(s.to) - x(s.from), 0)}" height="${H - T - B}" fill="${s.settled ? "rgba(0,229,168,.16)" : "rgba(251,191,36,.16)"}"/><text x="${x(s.from) + 2}" y="10">${s.label.split(" ")[0]}</text>`).join("");
    for (let k = 0; k <= 2; k++) {
      const hr = lo + (k / 2) * (hi - lo);
      out += `<text x="${L - 4}" y="${y(hr) + 3}" text-anchor="end">${Math.round(hr)}</text><text x="${x((k / 2) * end)}" y="${H - 6}" text-anchor="${k === 2 ? "end" : "middle"}">${Math.round((k / 2) * end)} min</text>`;
    }
    let path = "", drawing = false;
    g.hr.forEach((hr, i) => {
      if (!Number.isFinite(hr)) { drawing = false; return; }
      path += `${drawing ? "L" : "M"}${x(minutes[i]).toFixed(1)} ${y(hr).toFixed(1)}`;
      drawing = true;
    });
    return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Heart rate against minutes, with each stage window">${out}<path d="${path}" class="l-hr"/></svg>`;
  }

  // ---------- the tab ----------
  let started = false;
  async function open() {
    if (started) return;
    started = true;
    if (location.protocol === "file:") {
      $("add").innerHTML = '<p class="rest">Nothing can be saved when the page is opened on its own. Close it, then double-click <b>Open Running Lab</b> in the web folder.</p>';
      return;
    }
    $("add").innerHTML = '<p class="rest">Loading…</p>';
    try {
      data = await load();
    } catch (e) {
      started = false;
      $("add").innerHTML = `<p class="rest">The saved data could not be loaded: ${esc(e.message)}.</p>`;
      return;
    }
    $("more-counts").textContent = `${window.REAL ? "" : "Saved on this device only · "}${data.meta.length} runs · ${data.cal.length} cal stages`;
    for (const [name, draw] of Object.entries({ add: drawAdd, settings: drawSettings, stored: drawStored, backup: drawBackup, calibrate: drawCalibrate })) {
      try { draw(); } catch (e) { $(name).innerHTML = `<p class="rest">This part could not be shown: ${esc(e.message)}.</p>`; }
    }
  }

  // What the last save had to say, after the reload.
  function flash() {
    let messages = [];
    try { messages = JSON.parse(sessionStorage.getItem("flash")) || []; sessionStorage.removeItem("flash"); } catch { /* no storage, no message */ }
    const box = $("flash");
    box.hidden = !messages.length;
    box.innerHTML = messages.map((m) => `<p>${esc(m)}</p>`).join("");
  }
  flash();

  window.More = { open };
})();
