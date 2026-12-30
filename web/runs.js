// The Training tab: the run list and one run's figures and charts. The sums are the same as app.py's;
// tests/test_web_runs.py checks them against it.
"use strict";
(function () {
  const Parquet = typeof module !== "undefined" ? require("./parquet.js") : window.Parquet;
  const Sqlite = typeof module !== "undefined" ? require("./sqlite.js") : window.Sqlite;
  const DATA = "sample/ian/"; // made-up runs, laid out like the app's data/ian/ folder
  const SG_OFFSET = 8 * 3600;
  // In the page, what this browser has saved is laid over the folder's files (store.js).
  const read = (url, options) => (typeof window !== "undefined" && window.Store ? window.Store.fetch(url, options) : fetch(url, options));

  const num = (v) => typeof v === "number" && Number.isFinite(v);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

  // Python rounds an exact half to the even neighbour; JavaScript does not.
  function pyFixed(v, places) {
    const long = v.toFixed(places + 25);
    const cut = long.length - 25;
    if (/^50*$/.test(long.slice(cut))) {
      const down = long.slice(0, cut).replace(/\.$/, "");
      if (Number(down.slice(-1)) % 2 === 0) return down;
    }
    return v.toFixed(places);
  }
  const pyRound = (v) => Number(pyFixed(v, 0));

  const sgDate = (iso) => new Date(Date.parse(iso) + SG_OFFSET * 1000).toISOString().slice(0, 10);

  function paceStr(secPerKm) {
    if (!num(secPerKm) || secPerKm <= 0) return "--:--";
    const t = pyRound(secPerKm);
    return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
  }
  function hmsStr(sec) {
    if (!num(sec) || sec < 0) return "--:--";
    const s = pyRound(sec), two = (n) => String(n).padStart(2, "0");
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
    return h > 0 ? `${h}:${two(m)}:${two(s % 60)}` : `${m}:${two(s % 60)}`;
  }
  const hasHr = (m) => num(m.avg_hr) && m.avg_hr > 0;
  const pace = (m) => (m.distance_m > 0 ? paceStr(m.duration_sec / (m.distance_m / 1000)) : "—");

  // Runs with treadmill and outdoor pieces recorded back to back, counted as one run. Oldest first.
  function groupMixed(runs, maxGapMin = 20) {
    const groups = [];
    for (const m of [...runs].sort((a, b) => Date.parse(a.start_time_utc) - Date.parse(b.start_time_utc))) {
      const last = groups.length ? groups[groups.length - 1].at(-1) : null;
      if (last) {
        const gap = (Date.parse(m.start_time_utc) - Date.parse(last.start_time_utc)) / 1000 - last.duration_sec;
        if (m.sport !== "walking" && last.sport !== "walking" && !!m.is_indoor !== !!last.is_indoor && gap >= -5 && gap <= maxGapMin * 60) {
          groups[groups.length - 1].push(m);
          continue;
        }
      }
      groups.push([m]);
    }
    const sum = (list, f) => list.reduce((a, x) => a + f(x), 0);
    return groups.map((parts) => {
      if (parts.length === 1) return parts[0];
      const withHr = parts.filter(hasHr), hrTime = sum(withHr, (p) => p.duration_sec);
      const maxes = parts.map((p) => p.max_hr).filter(num);
      return {
        ...parts.reduce((a, b) => (b.distance_m > a.distance_m ? b : a)), // id, place and weather are the longest piece's
        start_time_utc: parts[0].start_time_utc,
        distance_m: sum(parts, (p) => p.distance_m),
        duration_sec: sum(parts, (p) => p.duration_sec),
        avg_hr: hrTime ? sum(withHr, (p) => p.avg_hr * p.duration_sec) / hrTime : null,
        max_hr: maxes.length ? Math.max(...maxes) : null,
        parts,
      };
    });
  }

  const withTreadmillSpeed = (m) =>
    m.treadmill_kmh ? { ...m, distance_m: Number(pyFixed((m.treadmill_kmh / 3.6) * m.duration_sec, 1)) } : m;

  // The same file, or the same run exported twice (app.py's find_duplicate).
  function findDuplicate(meta, existing) {
    const t0 = Date.parse(meta.start_time_utc), dur = Math.max(meta.duration_sec, 1);
    return existing.find((m) => (m.file_hash ?? null) === (meta.file_hash ?? null)
      || (Math.abs(Date.parse(m.start_time_utc) - t0) <= 90000 && Math.abs(m.duration_sec - meta.duration_sec) / dur < 0.15)) || null;
  }

  // Full history plus any run saved in the app that the history lacks. Oldest first (app.py's combine_runs).
  function combineRuns(history, saved) {
    let out = [...history];
    for (const m of saved) {
      if (m.treadmill_kmh) { // the history has the watch's distance for this run
        out = out.map((h) => (findDuplicate(m, [h]) ? { ...h, distance_m: m.distance_m, treadmill_kmh: m.treadmill_kmh } : h));
      }
    }
    out.push(...saved.filter((m) => !findDuplicate(m, history)));
    return out.sort((a, b) => Date.parse(a.start_time_utc) - Date.parse(b.start_time_utc));
  }

  // The history database (app.py's my-data.db): runs, workouts and Strava's own list. All empty if there is none.
  function readHistory(buffer) {
    const db = buffer && Sqlite.open(buffer);
    const listed = db ? db.table("strava_listed") : null;
    const real = db?.columns("strava_listed")?.find((c) => c.name === "Distance")?.type === "REAL";
    return {
      runs: db?.table("runs") || [],
      sets: db ? db.table("lifting_sets") : null,
      // Distance written as Python would print it: 5.0, not 5.
      listed: listed && listed.map((r) => ({ ...r, Distance: r.Distance === null ? "nan"
        : real && Number.isInteger(r.Distance) ? r.Distance.toFixed(1) : String(r.Distance) })),
      points: (runId) => (db?.table("trackpoints", (r) => r.run_id === runId) || []),
    };
  }

  // A run's readings out of the database, laid out like a run file's columns.
  function columnsOf(rows) {
    const raw = {};
    for (const col of rows.length ? Object.keys(rows[0]) : []) raw[col] = rows.map((r) => r[col]);
    if (raw.time) raw.time = raw.time.map((t) => (t === null ? null : Date.parse(t.replace(" ", "T")) / 1000));
    return raw;
  }

  // One run's readings as columns, oldest first. Empty cells become NaN.
  function points(buffer) {
    return tidy(Parquet.read(buffer));
  }
  function tidy(raw) {
    const n = (raw.time || []).length;
    const order = [...Array(n).keys()].sort((a, b) => (raw.elapsed_sec || raw.time)[a] - (raw.elapsed_sec || raw.time)[b]);
    const g = { n };
    for (const col of ["time", "elapsed_sec", "hr", "speed_ms", "lat", "lon", "distance_m", "altitude_m", "cadence_spm"]) {
      g[col] = order.map((i) => (raw[col] && raw[col][i] !== null ? raw[col][i] : NaN));
    }
    if (!raw.elapsed_sec) g.elapsed_sec = g.time.map((t) => t - g.time[0]);
    g.speed_kmh = g.speed_ms.map((v) => v * 3.6);
    return g;
  }

  function atTreadmillSpeed(g, kmh) {
    const ms = kmh / 3.6;
    return { ...g, speed_kmh: g.speed_kmh.map(() => kmh), speed_ms: g.speed_ms.map(() => ms), distance_m: g.elapsed_sec.map((s) => ms * s) };
  }

  const mean = (list) => {
    let total = 0, n = 0;
    for (const v of list) if (num(v)) { total += v; n++; }
    return n ? total / n : NaN;
  };

  // One [a, b] pair per whole second of running after the first 5 minutes, averaged within the second.
  function perSecond(g, a, b, keep) {
    const rows = [...Array(g.n).keys()].filter((i) => num(g.time[i]) && num(g[a][i]) && num(g[b][i]));
    const start = Math.min(...g.time.filter(num));
    const seconds = new Map();
    for (const i of rows.sort((x, y) => g.time[x] - g.time[y])) {
      const s = g.time[i] - start;
      if (s < 300 || !keep(i)) continue;
      const at = Math.floor(s);
      if (!seconds.has(at)) seconds.set(at, []);
      seconds.get(at).push(i);
    }
    return [...seconds.values()].map((ids) => ({ [a]: mean(ids.map((i) => g[a][i])), [b]: mean(ids.map((i) => g[b][i])) }));
  }
  const column = (rows, key) => rows.map((r) => r[key]);

  function heartRateDrift(g) {
    const d = perSecond(g, "hr", "speed_ms", (i) => g.speed_ms[i] >= 1000 / 660 && g.hr[i] > 0);
    if (d.length < 15 * 60) return null;
    const half = Math.floor(d.length / 2);
    const [first, second] = [d.slice(0, half), d.slice(half)].map((p) => mean(column(p, "speed_ms")) / mean(column(p, "hr")));
    return ((first - second) / first) * 100;
  }

  function cadenceFade(g) {
    const d = perSecond(g, "cadence_spm", "speed_ms", (i) => g.speed_ms[i] >= 1000 / 660 && g.cadence_spm[i] >= 140);
    if (d.length < 15 * 60) return null;
    const half = Math.floor(d.length / 2);
    const of = (part, key) => mean(column(part, key));
    const first = d.slice(0, half), second = d.slice(half);
    return {
      fade_spm: of(first, "cadence_spm") - of(second, "cadence_spm"),
      speed_change_pct: (of(second, "speed_ms") / of(first, "speed_ms") - 1) * 100,
    };
  }

  function speedCv(g) {
    const rows = [...Array(g.n).keys()].filter((i) => num(g.time[i]) && num(g.speed_ms[i]));
    if (!rows.length) return null;
    const start = Math.min(...g.time.filter(num));
    const v = rows.filter((i) => g.time[i] - start >= 300 && g.speed_ms[i] >= 1000 / 660).map((i) => g.speed_ms[i]);
    const m = mean(v);
    if (v.length <= 60 || m <= 0) return null;
    return Math.sqrt(v.reduce((a, x) => a + (x - m) ** 2, 0) / (v.length - 1)) / m;
  }

  function driftReading(drift, cv) {
    if (cv !== null && cv > 0.12) return "Pace varied a lot (intervals, hills or stops), so drift says little about this run.";
    if (drift < 3) return "Very little drift: pace and heart rate stayed well matched.";
    if (drift <= 5) return "Normal drift for a run of this length.";
    if (drift <= 10) return "Above 5%: heart rate rose against pace. Heat, heavy legs or too fast a start can cause this.";
    return "Large drift. Check for heat, dehydration, a late surge or a heart-rate sensor problem.";
  }

  function splits(g) {
    const known = g.distance_m.filter(num);
    if (!known.length || Math.max(...known) < 500) return [];
    const kms = new Map();
    let last = 0;
    g.distance_m.forEach((d, i) => {
      if (num(d)) last = d;
      const km = Math.floor(last / 1000) + 1;
      if (!kms.has(km)) kms.set(km, []);
      kms.get(km).push(i);
    });
    const rows = [];
    for (const [km, ids] of [...kms].sort((a, b) => a[0] - b[0])) {
      const a = ids[0], z = ids.at(-1);
      const dist = g.distance_m[z] - g.distance_m[a], dur = g.elapsed_sec[z] - g.elapsed_sec[a];
      if (dist < 150 || dur <= 5) continue;
      const v = dist / 1000 / (dur / 3600);
      const hr = mean(ids.map((i) => g.hr[i])), cad = mean(ids.map((i) => g.cadence_spm[i]));
      const alt = ids.map((i) => g.altitude_m[i]).filter(num);
      rows.push({
        km: dist >= 850 ? `${km}` : `${km} (${pyFixed(dist / 1000, 2)})`,
        pace: paceStr(v > 0 ? 3600 / v : NaN),
        speed_kmh: Number(pyFixed(v, 2)),
        hr: num(hr) ? Number(pyFixed(hr, 1)) : null,
        cadence: num(cad) ? pyRound(cad) : null,
        elev_d: alt.length >= 2 ? Number(pyFixed(alt.at(-1) - alt[0], 1)) : null,
      });
    }
    return rows;
  }

  // The pace line: middle speed of the 15 readings around each point, in minutes per km. Walking is left blank.
  function paceLine(g) {
    return g.speed_kmh.map((_, i) => {
      const w = g.speed_kmh.slice(Math.max(0, i - 7), i + 8).filter(num).sort((a, b) => a - b);
      if (w.length < 3) return NaN;
      const mid = w.length >> 1;
      const spd = w.length % 2 ? w[mid] : (w[mid - 1] + w[mid]) / 2;
      return spd > 4 ? 60 / spd : NaN;
    });
  }

  function quantile(sorted, q) {
    const at = (sorted.length - 1) * q, low = Math.floor(at);
    return sorted[low] + (sorted[Math.min(low + 1, sorted.length - 1)] - sorted[low]) * (at - low);
  }

  function summary(runs) {
    const dist = runs.map((m) => m.distance_m);
    return {
      runs: runs.length,
      total: `${pyFixed(dist.reduce((a, b) => a + b, 0) / 1000, 0)} km`,
      longest: `${pyFixed(Math.max(...dist) / 1000, 1)} km`,
    };
  }
  const tableRow = (r) => ({ date: sgDate(r.start_time_utc), km: Number(pyFixed(r.distance_m / 1000, 2)), pace: pace(r), hr: hasHr(r) ? pyRound(r.avg_hr) : null });
  const dewLabel = (dp) => (dp < 16 ? "Comfortable" : dp < 20 ? "Sticky" : dp < 23 ? "Oppressive" : "Severe");
  const partLabel = (m) => `${m.is_indoor ? "Treadmill" : "Outdoor"} ${pyFixed(m.distance_m / 1000, 1)} km`;

  // Everything shown for one run (or one part of a mixed run), worked out but not yet drawn.
  function detail(m, readings) {
    const g = m.treadmill_kmh ? atTreadmillSpeed(readings, Number(m.treadmill_kmh)) : readings;
    const drift = heartRateDrift(g), fade = cadenceFade(g);
    return {
      g,
      distance: `${pyFixed(m.distance_m / 1000, 2)} km`,
      time: hmsStr(m.duration_sec),
      pace: pace(m),
      hr: hasHr(m) ? pyFixed(m.avg_hr, 0) : "—",
      drift: drift === null ? "—" : `${pyFixed(drift, 1)}%`,
      fade: fade === null ? "—" : `${pyFixed(fade.fade_spm, 0)} spm`,
      reading: drift === null ? "" : driftReading(drift, speedCv(g)),
      splits: splits(g),
    };
  }

  // The app's list of runs, the way app.py reads it: runs with no file are left out.
  async function loadRuns() {
    const index = await read(DATA + "runs_meta.json", { cache: "no-store" });
    if (!index.ok) throw new Error("runs_meta.json is missing");
    const meta = await index.json();
    const out = await Promise.all(meta.map(async (entry) => {
      const url = DATA + "runs/" + encodeURIComponent(entry.run_id) + ".parquet";
      const legacy = !("is_indoor" in entry);
      const file = await read(url, { method: legacy ? "GET" : "HEAD", cache: "no-store" });
      if (!file.ok) return null;
      const m = { ...entry };
      if (legacy) {
        try {
          const g = points(await file.arrayBuffer());
          m.is_indoor = !g.lat.some(num) || !g.lon.some(num);
        } catch { m.is_indoor = null; }
      }
      return withTreadmillSpeed(m);
    }));
    return out.filter(Boolean).sort((a, b) => (a.start_time_utc < b.start_time_utc ? -1 : a.start_time_utc > b.start_time_utc ? 1 : 0));
  }

  let stored = null; // the database, read once
  const history = () => (stored ||= (async () => {
    // the browser's own copy once something has been imported
    const file = await (typeof window === "undefined" ? fetch : window.Store.fetch)(DATA + "history.db", { cache: "no-store" });
    if (file.status === 404) return readHistory(null);
    if (!file.ok) throw new Error("the history database could not be opened");
    return readHistory(await file.arrayBuffer());
  })().catch((e) => { stored = null; throw e; }));

  // Every run, from the app's own files and the history database. Oldest first, pieces not yet joined.
  async function loadAll() {
    const [past, saved] = await Promise.all([history(), loadRuns()]);
    return combineRuns(past.runs, saved);
  }

  const api = { findDuplicate, combineRuns, readHistory, columnsOf, tidy, history, loadAll, paceStr, hmsStr, groupMixed, withTreadmillSpeed, points, heartRateDrift, cadenceFade, speedCv, driftReading, splits, paceLine, loadRuns, summary, tableRow, detail, sgDate, pyFixed, pyRound, dewLabel };
  if (typeof module !== "undefined") { module.exports = api; return; }

  // ---------- drawing ----------
  const $ = (id) => document.getElementById(id);
  const W = 340, H = 220, LEFT = 30, RIGHT = 36, TOP = 8, BOTTOM = 22;

  const metric = (label, value) => `<div><span>${label}</span><b>${esc(value)}</b></div>`;

  function chart(d) {
    const g = d.g, pm = paceLine(g);
    const hrs = g.hr.filter(num), paces = pm.filter(num).sort((a, b) => a - b);
    const tMax = Math.max(...g.elapsed_sec.filter(num), 1) / 60;
    const x = (i) => LEFT + (g.elapsed_sec[i] / 60 / tMax) * (W - LEFT - RIGHT);
    const hrLo = hrs.length ? Math.floor(Math.min(...hrs) / 10) * 10 : 100;
    const hrHi = hrs.length ? Math.max(Math.ceil(Math.max(...hrs) / 10) * 10, hrLo + 10) : 180;
    const paceFast = paces.length ? quantile(paces, 0.02) - 0.2 : 4;
    const paceSlow = paces.length ? quantile(paces, 0.98) + 0.2 : 8;
    const yHr = (v) => TOP + ((hrHi - v) / (hrHi - hrLo)) * (H - TOP - BOTTOM);
    const yPace = (v) => TOP + ((Math.min(Math.max(v, paceFast), paceSlow) - paceFast) / (paceSlow - paceFast)) * (H - TOP - BOTTOM); // faster is higher
    const path = (values, y) => {
      let out = "", drawing = false;
      values.forEach((v, i) => {
        if (!num(v)) { drawing = false; return; }
        out += `${drawing ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`;
        drawing = true;
      });
      return out;
    };
    let marks = "";
    for (let k = 0; k <= 4; k++) {
      const y = TOP + (k / 4) * (H - TOP - BOTTOM);
      marks += `<line x1="${LEFT}" x2="${W - RIGHT}" y1="${y}" y2="${y}" class="grid"/>`;
      if (hrs.length) marks += `<text x="${LEFT - 4}" y="${y + 3}" text-anchor="end" class="t-hr">${Math.round(hrHi - (k / 4) * (hrHi - hrLo))}</text>`;
      if (paces.length) marks += `<text x="${W - RIGHT + 4}" y="${y + 3}" class="t-pace">${paceStr((paceFast + (k / 4) * (paceSlow - paceFast)) * 60)}</text>`;
      const at = (k / 4) * tMax;
      marks += `<text x="${LEFT + (k / 4) * (W - LEFT - RIGHT)}" y="${H - 8}" text-anchor="middle">${Math.round(at)}</text>`;
    }
    return `<div class="key"><span class="t-hr">Heart rate (bpm, left)</span><span class="t-pace">Pace (min/km, right)</span></div>
      <svg id="run-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Heart rate and pace against minutes run">
      ${marks}<path d="${path(pm, yPace)}" class="l-pace"/><path d="${path(g.hr, yHr)}" class="l-hr"/>
      <line id="cursor" y1="${TOP}" y2="${H - BOTTOM}" class="cursor" hidden/></svg>
      <p id="readout" class="note">Minutes run along the bottom. Touch the chart to read a point.</p>`;
  }

  function route(g) {
    const ids = [...Array(g.n).keys()].filter((i) => num(g.lat[i]) && num(g.lon[i])).filter((_, k) => k % 3 === 0);
    if (ids.length < 2) return "";
    const lats = ids.map((i) => g.lat[i]), lons = ids.map((i) => g.lon[i]), hrs = ids.map((i) => g.hr[i]).filter(num);
    const squash = Math.cos((mean(lats) * Math.PI) / 180);
    const x0 = Math.min(...lons) * squash, y0 = Math.max(...lats);
    const size = Math.max(Math.max(...lons) * squash - x0, y0 - Math.min(...lats), 1e-4);
    const offX = (size - (Math.max(...lons) * squash - x0)) / 2, offY = (size - (y0 - Math.min(...lats))) / 2;
    const lo = Math.min(...hrs), hi = Math.max(...hrs);
    const colour = (hr) => (num(hr) ? `hsl(${Math.round(220 - 220 * ((hr - lo) / (hi - lo || 1)))} 85% 62%)` : "#8d98a3");
    const dots = ids.map((i) => `<circle cx="${((g.lon[i] * squash - x0 + offX) / size * 300 + 10).toFixed(1)}" cy="${((y0 - g.lat[i] + offY) / size * 300 + 10).toFixed(1)}" r="3.5" fill="${colour(g.hr[i])}"/>`).join("");
    return `<h3 class="section-h">Route</h3><div class="card"><svg class="route" viewBox="0 0 320 320" role="img" aria-label="Shape of the route">${dots}</svg>
      <p class="note">The shape only, with no street map.${hrs.length ? ` Blue is your lowest heart rate (${Math.round(lo)}), red your highest (${Math.round(hi)}).` : ""}</p></div>`;
  }

  function detailHtml(m, d) {
    const wx = typeof m.weather === "string" ? JSON.parse(m.weather) : m.weather || {};
    const bits = [];
    if ([wx.temp_c, wx.rh_pct, wx.dew_c].every(num)) bits.push(`${wx.temp_c.toFixed(1)}°C · RH ${pyFixed(wx.rh_pct, 0)}% · dew point ${wx.dew_c.toFixed(1)}°C (<b>${dewLabel(wx.dew_c)}</b>)`);
    if (m.elev_gain_m) bits.push(`Climb <b>+${pyFixed(m.elev_gain_m, 0)} m</b>`);
    let out = `<div class="metrics four">${metric("Distance", d.distance)}${metric("Time", d.time)}${metric("Avg pace", d.pace)}${metric("Avg HR", d.hr)}</div>`;
    if (bits.length) out += `<p class="card">${bits.join(" · ")}</p>`;
    if (!d.g.n) return out + '<p class="rest">This run has no readings stored.</p>';
    if (m.treadmill_kmh) out += `<p class="note">Uses the ${esc(m.treadmill_kmh)} km/h treadmill speed you entered in Coach, not the watch's speed.</p>`;
    out += `<div class="metrics">${metric("Heart-rate drift", d.drift)}${metric("Cadence fade", d.fade)}</div>
      <p class="note">A dash means there was not enough steady running to measure. Both need 15 minutes after warm-up.</p>`;
    if (d.reading) out += `<p class="note">${d.reading}</p>`;
    out += `<div class="card">${chart(d)}</div>`;
    if (!m.is_indoor) out += route(d.g);
    if (d.splits.length) {
      const dash = (v) => (v === null ? "—" : v);
      out += `<h3 class="section-h">Splits</h3><div class="card scroll"><table><thead><tr><th>km</th><th>Pace</th><th>km/h</th><th>HR</th><th>Cad</th><th>Elev Δ</th></tr></thead><tbody>${d.splits.map((s) =>
        `<tr><td>${s.km}</td><td>${s.pace}</td><td>${s.speed_kmh.toFixed(2)}</td><td>${s.hr === null ? "—" : s.hr.toFixed(1)}</td><td>${dash(s.cadence)}</td><td>${s.elev_d === null ? "—" : s.elev_d.toFixed(1)}</td></tr>`).join("")}</tbody></table></div>`;
    }
    return out;
  }

  function touchChart(g) {
    const svg = $("run-chart");
    if (!svg) return;
    const pm = paceLine(g), tMax = Math.max(...g.elapsed_sec.filter(num), 1);
    const move = (e) => {
      const box = svg.getBoundingClientRect();
      const share = Math.min(Math.max((((e.clientX - box.left) / box.width) * W - LEFT) / (W - LEFT - RIGHT), 0), 1);
      let i = g.elapsed_sec.findIndex((s) => s >= share * tMax);
      if (i < 0) i = g.n - 1;
      const cursor = $("cursor");
      cursor.removeAttribute("hidden");
      cursor.setAttribute("x1", LEFT + (g.elapsed_sec[i] / tMax) * (W - LEFT - RIGHT));
      cursor.setAttribute("x2", cursor.getAttribute("x1"));
      $("readout").textContent = `At ${hmsStr(g.elapsed_sec[i])}: ${num(g.hr[i]) ? Math.round(g.hr[i]) + " bpm" : "no heart rate"} · ${num(pm[i]) ? paceStr(pm[i] * 60) + " /km" : "no pace"}`;
    };
    svg.addEventListener("pointerdown", move);
    svg.addEventListener("pointermove", move);
  }

  let asked = 0; // only the last run tapped gets drawn

  async function showRun(run, part) {
    const mine = ++asked;
    const longest = run.parts ? run.parts.reduce((best, p, j) => (p.distance_m > run.parts[best].distance_m ? j : best), 0) : 0;
    const n = part === undefined ? longest : part;
    const m = run.parts ? run.parts[n] : run;
    let head = `<h2 class="section-h">${sgDate(run.start_time_utc)} · ${pyFixed(run.distance_m / 1000, 1)} km</h2>`;
    if (run.parts) {
      head += `<p class="note">One run in ${run.parts.length} parts, ${hmsStr(run.duration_sec)} of running without the breaks. Pick a part to see it.</p>
        <div class="parts">${run.parts.map((p, j) => `<button type="button" class="glass" data-part="${j}" aria-pressed="${j === n}">${j + 1}. ${partLabel(p)}</button>`).join("")}</div>`;
    }
    const box = $("run-detail");
    box.innerHTML = head + '<p class="rest">Opening the run…</p>';
    for (const b of box.querySelectorAll("[data-part]")) b.addEventListener("click", () => showRun(run, Number(b.dataset.part)));
    let body, d;
    try {
      const file = await read(DATA + "runs/" + encodeURIComponent(m.run_id) + ".parquet", { cache: "no-store" });
      let readings;
      if (file.ok) readings = points(await file.arrayBuffer());
      else {
        const rows = (await history()).points(m.run_id);
        if (file.status !== 404 || !rows.length) throw new Error("the file is missing");
        readings = tidy(columnsOf(rows));
      }
      d = detail(m, readings);
      body = detailHtml(m, d);
    } catch (e) {
      body = `<p class="rest">This run could not be read: ${esc(e.message)}.</p>`;
    }
    if (mine !== asked) return;
    box.querySelector(".rest").remove();
    box.insertAdjacentHTML("beforeend", body);
    if (d) touchChart(d.g);
  }

  async function start() {
    const box = $("runs");
    if (location.protocol === "file:") {
      box.innerHTML = '<p class="rest">The runs cannot load when the page is opened on its own. Close it, then double-click <b>Open Running Lab</b> in the web folder.</p>';
      return;
    }
    box.innerHTML = '<p class="rest">Loading runs…</p>';
    let runs;
    try {
      runs = groupMixed(await loadAll());
    } catch (e) {
      box.innerHTML = `<p class="rest">The runs could not be loaded: ${esc(e.message)}.</p>`;
      return;
    }
    if (!runs.length) { box.innerHTML = '<p class="rest">No runs yet.</p>'; return; }
    const s = summary(runs), newest = [...runs].reverse();
    box.innerHTML = `<div class="metrics">${metric("Runs", s.runs)}${metric("Total", s.total)}${metric("Longest", s.longest)}</div>
      <div class="card run-list"><table><thead><tr><th>Date</th><th>km</th><th>Pace</th><th>Avg HR</th></tr></thead><tbody>${newest.map((r, i) => {
        const t = tableRow(r);
        return `<tr data-i="${i}"><td><button type="button">${t.date}</button></td><td>${t.km.toFixed(2)}</td><td>${t.pace}</td><td>${t.hr === null ? "—" : t.hr}</td></tr>`;
      }).join("")}</tbody></table></div>
      <p class="note">Tap a row to see that run. The newest is shown until you do.</p><div id="run-detail"></div>`;
    const rows = [...box.querySelectorAll("tr[data-i]")];
    const pick = (i) => {
      rows.forEach((r, j) => r.classList.toggle("picked", j === i));
      showRun(newest[i]);
    };
    rows.forEach((r, i) => r.addEventListener("click", () => pick(i)));
    pick(0);
  }

  let started = false;
  window.Runs = { ...api, open: () => { if (!started) { started = true; start(); } } };
})();
