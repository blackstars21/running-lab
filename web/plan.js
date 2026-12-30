// Draws the Plan tab. The sums are in model.js; the words and choices follow app.py's render_planner.
"use strict";
(function () {
  const $ = (id) => document.getElementById(id);
  const DATA = "sample/ian/";
  const SG_LATLON = [1.3521, 103.8198];
  const { pyFixed, pyRound, paceStr, dewLabel } = Runs;

  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  const fixed = (v, places) => pyFixed(v, places);
  const paceSec = (kmh) => (Number.isFinite(kmh) && kmh > 0 ? 3600 / kmh : NaN);
  const paceOf = (kmh) => (kmh === null ? "--:--" : paceStr(paceSec(kmh)));
  const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);

  let data = null; // everything read from the saved files
  // What is picked on screen. null means "not chosen yet", so the app's default is used.
  const pick = { env: "Outdoor", engine: null, dir: "pace", unit: "pace", hr: null, zone: null, speed: 10.9, min: 5, sec: 30, dew: null };
  let weather = { state: "none" };
  let conditionsOpen = false;

  async function optional(name, fallback) {
    const res = await Store.fetch(DATA + name, { cache: "no-store" });
    if (res.status === 404) return fallback;
    if (!res.ok) throw new Error(`${name} could not be read`);
    return res.json();
  }

  async function load() {
    const [meta, saved, cal] = await Promise.all([Runs.loadRuns(), optional("user_settings.json", {}), optional("calibration.json", [])]);
    const settings = { ...Model.DEFAULTS };
    for (const k of Object.keys(settings)) if (k in saved) settings[k] = saved[k];
    const parts = await Promise.all(meta.map(async (m) => {
      const res = await Store.fetch(DATA + "runs/" + encodeURIComponent(m.run_id) + ".parquet", { cache: "no-store" });
      if (!res.ok) throw new Error("a run file is missing");
      return Model.processRun(Parquet.read(await res.arrayBuffer()), settings, m.treadmill_kmh);
    }));
    const lastOutdoor = [...meta].reverse().find((m) => !m.is_indoor && m.start_lat !== null && m.start_lat !== undefined);
    return {
      settings, cal: Array.isArray(cal) ? cal : [], clean: parts.flat(), meta,
      metaById: Object.fromEntries(meta.map((m) => [m.run_id, m])),
      zones: Model.buildHrZones(Math.trunc(settings.hr_max), Math.trunc(settings.hr_rest)),
      place: lastOutdoor ? [lastOutdoor.start_lat, lastOutdoor.start_lon] : SG_LATLON,
      placeName: lastOutdoor ? "your last outdoor run's start" : "central Singapore",
    };
  }

  // ---------- weather ----------
  async function getWeather() {
    weather = { state: "loading" };
    draw();
    try {
      // Rounded to about 100 m before it is sent; nothing else about you goes with it.
      const [lat, lon] = data.place.map((v) => Number(v).toFixed(3));
      const res = await fetch(`https://api.open-meteo.com/v1/forecast?latitude=${lat}&longitude=${lon}&current=temperature_2m,relative_humidity_2m,dew_point_2m`,
        { signal: AbortSignal.timeout(6000) });
      if (!res.ok) throw new Error("bad answer");
      const c = (await res.json()).current;
      if (!Number.isFinite(c?.dew_point_2m)) throw new Error("no dew point");
      weather = { state: "ok", temp: c.temperature_2m, rh: c.relative_humidity_2m, dew: c.dew_point_2m, at: new Date() };
      pick.dew = pyRound(clamp(c.dew_point_2m, 8, 28));
    } catch {
      weather = { state: "failed" };
    }
    draw();
  }

  function weatherHtml() {
    let text;
    if (weather.state === "ok") {
      const bits = [];
      if (Number.isFinite(weather.temp)) bits.push(`${weather.temp.toFixed(1)}°C`);
      if (Number.isFinite(weather.rh)) bits.push(`RH ${fixed(weather.rh, 0)}%`);
      bits.push(`dew point ${weather.dew.toFixed(1)}°C (<b>${dewLabel(weather.dew)}</b>)`);
      const at = weather.at.toLocaleTimeString("en-SG", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Singapore" });
      text = `${bits.join(" · ")}<br><small>Open-Meteo, near ${data.placeName}, fetched ${at}.</small>`;
    } else if (weather.state === "loading") text = "Asking the weather service…";
    else if (weather.state === "failed") text = "<b>Couldn't reach the weather service.</b> No current weather is shown, and the planner keeps the dew point it had.";
    else text = "Current weather has not been fetched.";
    return `<div class="card weather"><p id="weather-text" role="status">${text}</p>
      <button type="button" class="glass" id="get-weather"${weather.state === "loading" ? " disabled" : ""}>Use live weather</button></div>`;
  }

  // ---------- pieces ----------
  const choices = (name, label, options) => `<div class="parts" role="group" aria-label="${label}">${options.map(([value, text]) =>
    `<button type="button" class="glass" data-pick="${name}" data-value="${value}" aria-pressed="${pick[name] === value}">${text}</button>`).join("")}</div>`;
  const empty = (title, body) => `<div class="rest empty"><b>${title}</b><br>${body}</div>`;

  function ribbon(hr, active) {
    const zones = data.zones, lo = zones[0].lo_bpm, hi = zones[zones.length - 1].hi_bpm;
    const found = Model.zoneForHr(zones, hr), z = found || zones[0], i = zones.indexOf(z);
    const frac = found ? clamp((hr - z.lo_bpm) / Math.max(z.hi_bpm - z.lo_bpm, 1), 0, 1) : 0;
    return `<div class="ribbon">${zones.map((s) => `<span class="${s.code === active ? "on" : ""}" style="--c:${s.color}"></span>`).join("")}<div class="pin" style="left:${((i + frac) * 20).toFixed(1)}%"></div></div>
      <div class="ribbon-lbl"><span>${lo} bpm</span><span>${hi} bpm</span></div>`;
  }

  const envLabel = () => (pick.env === "Outdoor" ? "Outdoor (SG)" : "Indoor (air-con)");
  const beyond = (model, v) => v < model.v_min - 1 || v > model.v_max + 1;
  const chipFar = '<span class="hero-chip">Extrapolated beyond your data</span>';

  // ---------- the answer and the zone cards (redrawn as the slider moves) ----------
  function answerHtml(model, note) {
    const { zones, settings } = data;
    let hero = "", active = null;
    if (pick.dir === "pace") {
      const [vMid, vLo, vHi] = Model.predictSpeedFromHr(model, pick.hr);
      const z = Model.zoneForHr(zones, pick.hr);
      active = z ? z.code : null;
      if (vMid && vMid > 3) {
        const pMid = paceSec(vMid);
        const badge = pick.env === "Indoor" ? `Treadmill ${fixed(vMid, 1)} km/h` : pMid <= settings.cutoff_pace_sec ? "GPS-reliable pace" : "Slow-GPS zone: run by feel/HR";
        hero = `<div class="hero" style="--zc:${z ? z.color : "#8D98A3"}">
          <div class="hero-zone"><i></i><span><b>${z ? `${z.code} ${z.name}` : "Below Z1"}</b> · ${pick.hr} bpm · ${envLabel()}</span></div>
          <div class="hero-row"><div class="hero-value">${paceStr(pMid)}<span class="hero-unit">/km</span></div><div class="hero-alt">${fixed(vMid, 1)} km/h</div></div>
          ${ribbon(pick.hr, active)}
          <div class="hero-sub">Typical window (about 2 days in 3) <b>${paceOf(vHi)} – ${paceOf(vLo)} /km</b><br>${z ? z.feel : "Walking / warm-up effort"}</div>
          <span class="hero-chip">${badge}</span>${beyond(model, vMid) ? chipFar : ""}</div>`;
      } else hero = '<p class="rest warn">That heart rate is outside what this curve can predict. Try Smart Linear in Settings or add calibration stages.</p>';
    } else {
      const bySpeed = pick.unit === "speed";
      const tp = bySpeed ? paceSec(pick.speed) : pick.min * 60 + pick.sec;
      const v = bySpeed ? pick.speed : tp > 0 ? 3600 / tp : NaN;
      const [mid, lo, hi] = Model.predictHrFromSpeed(model, v);
      const z = Model.zoneForHr(zones, mid);
      active = z ? z.code : null;
      hero = `<div class="hero" style="--zc:${z ? z.color : "#8D98A3"}">
        <div class="hero-zone"><i></i><span>Settled heart rate at <b>${paceStr(tp)} /km</b> (${fixed(v, 1)} km/h) · ${envLabel()}</span></div>
        <div class="hero-row"><div class="hero-value">${fixed(mid, 0)}<span class="hero-unit">bpm</span></div><div class="hero-alt">${z ? `${z.code} ${z.name}` : "Below Z1"}</div></div>
        ${ribbon(mid, active)}
        <div class="hero-sub">Typical range <b>${fixed(lo, 0)} – ${fixed(hi, 0)} bpm</b> (about 2 days in 3, day-to-day swing included)<br>${z ? z.feel : "Very easy"}</div>
        ${beyond(model, v) ? chipFar : ""}</div>`;
    }

    const [cls, , title, msg] = Model.assessModelConfidence(model);
    const cards = zones.map((zz) => {
      const slow = Model.predictSpeedFromHr(model, zz.lo_bpm)[0], fast = Model.predictSpeedFromHr(model, zz.hi_bpm)[0];
      const range = `${zz.lo_bpm}–${zz.hi_bpm} bpm`;
      let main = "Needs more data", sub = range;
      if (slow && fast && slow > 3) {
        main = `${paceOf(fast)} – ${paceOf(slow)} /km`;
        sub = (pick.env === "Indoor" ? `${fixed(slow, 1)}–${fixed(fast, 1)} km/h · ` : "") + range;
        if (fast > model.v_max + 1 || slow < model.v_min - 1) sub += " · beyond your data, rough";
      }
      return `<div class="zone${zz.code === active ? " active" : ""}" style="--zc:${zz.color}"><div><div class="zone-name">${zz.code} · ${zz.name}</div>
        <div class="zone-desc">${zz.feel}</div></div><div class="zone-right"><div class="zone-pace">${main}</div><div class="zone-hr">${sub}</div></div></div>`;
    }).join("");

    return `${hero}<div class="conf ${cls}"><span class="dot"></span><div><b>${title}</b>: ${msg}<br><small>${esc(note)}</small></div></div>
      <h2 class="section-h">Your zones · ${envLabel()}</h2>${cards}`;
  }

  // ---------- the whole tab ----------
  function fitted() {
    const { settings, cal, clean } = data;
    if (pick.engine === "Calibration") {
      const model = Model.fitCalibrationModel(cal, pick.env, Number(settings.manual_heat_offset_bpm));
      if (!model) return { nothing: empty("No calibration yet", "Run a step test and extract its stages in <b>Calibrate</b> (in the current app), or switch to <b>My runs</b>.") };
      const off = model.heat_offset_bpm, sign = off < 0 || Object.is(off, -0) ? "" : "+";
      return { model, note: `Calibration · ${model.n} stages · outdoor heat offset ${sign}${fixed(off, 0)} bpm (${model.heat_empirical ? "measured" : "estimated"})` };
    }
    if (!clean.length) return { nothing: empty("No runs to learn from yet", "Add a <b>.fit</b>, <b>.tcx</b> or <b>.gpx</b> run in the current app to unlock personal HR pacing.") };
    const [model, rows] = Model.modelForEnv(clean, pick.env, settings);
    const env = pick.env.toLowerCase();
    if (!model) {
      return { nothing: empty(`No usable ${env} runs yet`, `Switch to ${pick.env === "Outdoor" ? "Indoor" : "Outdoor"}, add an ${env} run, or use <b>Calibration</b>, which can translate between environments.`) };
    }
    const dates = rows.map((r) => r.run_date).sort();
    let note = `${model.n_runs} ${env} run(s) · ${dates[0]} → ${dates[dates.length - 1]} · recent runs weighted (half-life ${settings.half_life_days} d)`;
    const daysOld = Math.floor((Date.now() / 1000 - rows.reduce((m, r) => Math.max(m, r.time), 0)) / 86400);
    if (daysOld >= 14) note += ` · last ${env} run was ${daysOld} days ago, so this may be out of date`;
    const heat = pick.env === "Outdoor" ? Model.fitHeatModel(model, data.metaById, Number(settings.half_life_days)) : null;
    return { model, note, heat };
  }

  let shown = null; // the model and note now on screen

  function drawAnswer() {
    $("plan-answer").innerHTML = answerHtml(shown.model, shown.note);
  }

  function conditionsHtml(heat) {
    const hs = heat.slope_bpm_per_c;
    return `<details class="conditions"${conditionsOpen ? " open" : ""}><summary class="glass">Conditions · dew point <span id="dew-now">${pick.dew}</span>°C · your heat cost ${fixed(hs, 1)} bpm/°C${heat.p >= 0.1 ? " (rough)" : ""}</summary>
      <div class="card"><label for="dew">Expected dew point: <b><span id="dew-value">${pick.dew}</span>°C</b></label>
      <input type="range" id="dew" min="8" max="28" step="1" value="${pick.dew}">
      <p class="note">Your baseline reflects ~${fixed(heat.dew_ref, 0)}°C dew point (recent runs). Measured from ${heat.n} outdoor runs with weather data (90% range ${fixed(Math.max(heat.lo90, 0), 1)}–${fixed(Math.max(heat.hi90, 0), 1)} bpm/°C). SG evenings are typically 23–26°C dew point.</p></div></details>`;
  }

  function draw() {
    const box = $("planner"), { zones, settings, cal } = data;
    const focused = document.activeElement;
    const back = box.contains(focused) && focused.dataset.pick ? `[data-pick="${focused.dataset.pick}"][data-value="${focused.dataset.value}"]` : focused?.id ? "#" + focused.id : "";
    if (pick.engine === null) pick.engine = cal.length >= 2 && new Set(cal.map((p) => String(p.env))).size === 2 ? "Calibration" : "Runs";
    const lowest = Math.trunc(settings.hr_rest + 40), highest = Math.trunc(settings.hr_max);
    if (pick.hr === null || pick.hr < lowest || pick.hr > highest) pick.hr = clamp(zones[1].mid_bpm, lowest, highest);

    const f = fitted();
    let out = choices("env", "Where are you running?", [["Outdoor", "Outdoor (SG)"], ["Indoor", "Indoor (air-con)"]])
      + choices("engine", "Model", [["Runs", "My runs"], ["Calibration", "Calibration"]])
      + weatherHtml();
    if (f.nothing) {
      shown = null;
      box.innerHTML = out + f.nothing;
    } else {
      let model = f.model;
      if (f.heat) {
        if (pick.dew === null) pick.dew = pyRound(clamp(f.heat.dew_ref, 8, 28));
        model = Model.shiftModel(f.model, f.heat.slope_bpm_per_c * (pick.dew - f.heat.dew_ref));
        out += conditionsHtml(f.heat);
      }
      shown = { model, note: f.note, base: f.model, heat: f.heat };
      out += choices("dir", "Calculator", [["pace", "Pace from heart rate"], ["hr", "Heart rate from pace"]]);
      if (pick.dir === "pace") {
        out += `<div class="parts" role="group" aria-label="Jump to zone">${zones.map((z) => `<button type="button" class="glass" data-zone="${z.code}" aria-pressed="${pick.zone === z.code}">${z.code} ${z.name}</button>`).join("")}</div>
          <label class="field" for="hr">Target heart rate: <b><span id="hr-value">${pick.hr}</span> bpm</b></label>
          <input type="range" id="hr" min="${lowest}" max="${highest}" step="1" value="${pick.hr}">`;
      } else {
        out += choices("unit", "Enter", [["pace", "Pace (min/km)"], ["speed", "Speed (km/h)"]]);
        out += pick.unit === "speed"
          ? `<div class="inputs"><label class="field">Speed (km/h)<input type="number" id="speed" min="4" max="25" step="0.1" inputmode="decimal" value="${pick.speed.toFixed(1)}"></label></div>`
          : `<div class="inputs"><label class="field">Pace: minutes<input type="number" id="min" min="2" max="12" step="1" inputmode="numeric" value="${pick.min}"></label>
             <label class="field">Pace: seconds<input type="number" id="sec" min="0" max="59" step="5" inputmode="numeric" value="${pick.sec}"></label></div>`;
      }
      box.innerHTML = out + '<div id="plan-answer"></div>';
      drawAnswer();
    }
    const details = box.querySelector("details");
    details?.addEventListener("toggle", () => (conditionsOpen = details.open));
    if (back) box.querySelector(back)?.focus({ preventScroll: true });
  }

  function onClick(e) {
    const button = e.target.closest("button");
    if (!button || !data) return;
    if (button.id === "get-weather") return getWeather();
    if (button.dataset.zone) {
      const z = data.zones.find((s) => s.code === button.dataset.zone);
      pick.zone = z.code;
      pick.hr = clamp(z.mid_bpm, Math.trunc(data.settings.hr_rest + 40), Math.trunc(data.settings.hr_max));
    } else if (button.dataset.pick) pick[button.dataset.pick] = button.dataset.value;
    else return;
    draw();
  }

  // Sliders and boxes redraw only the answer, so the control under the finger stays put.
  function onInput(e) {
    const { id, value } = e.target;
    if (!shown) return;
    if (id === "hr") {
      pick.hr = Number(value);
      pick.zone = null;
      $("hr-value").textContent = value;
      for (const b of $("planner").querySelectorAll("[data-zone]")) b.setAttribute("aria-pressed", "false");
    } else if (id === "dew") {
      pick.dew = Number(value);
      $("dew-value").textContent = value;
      $("dew-now").textContent = value;
      shown.model = Model.shiftModel(shown.base, shown.heat.slope_bpm_per_c * (pick.dew - shown.heat.dew_ref));
    } else if (id === "speed" || id === "min" || id === "sec") {
      const v = Number(value), lo = Number(e.target.min), hi = Number(e.target.max);
      if (value === "" || v < lo || v > hi) return; // half-typed: keep the last answer
      pick[id] = id === "speed" ? v : Math.round(v);
    } else return;
    drawAnswer();
  }

  async function start() {
    const box = $("planner");
    if (location.protocol === "file:") {
      box.innerHTML = '<p class="rest">The planner cannot read your runs when the page is opened on its own. Close it, then double-click <b>Open Running Lab</b> in the web folder.</p>';
      return;
    }
    box.innerHTML = '<p class="rest">Learning from your runs…</p>';
    try {
      data = await load();
      draw();
    } catch (e) {
      data = null;
      started = false; // try again when the tab is opened again
      box.innerHTML = `<p class="rest">The planner could not be loaded: ${esc(e.message)}.</p>`;
    }
  }

  let started = false;
  $("planner").addEventListener("click", onClick);
  $("planner").addEventListener("input", onInput);
  // A box left with an impossible number goes back to the number in use.
  $("planner").addEventListener("change", (e) => {
    if (["speed", "min", "sec"].includes(e.target.id)) e.target.value = e.target.id === "speed" ? pick.speed.toFixed(1) : pick[e.target.id];
  });
  window.Plan = { load, open: () => { if (!started) { started = true; start(); } } };
})();
