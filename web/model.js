// The pace planner's sums, rewritten from app.py. Function names match app.py's;
// tests/test_web_planner.py runs both on the same made-up runs and compares them.
"use strict";
(function () {
  const Runs = typeof module !== "undefined" ? require("./runs.js") : window.Runs;
  const { pyFixed, pyRound } = Runs;

  const PRIOR_SLOPE = 10, PRIOR_STRENGTH = 25, MODEL_LOOKBACK_DAYS = 180;
  const DEFAULTS = {
    hr_max: 196, hr_rest: 52, cutoff_pace_sec: 390, fastest_pace_sec: 150, hr_lag_sec: 25, bin_sec: 15,
    half_life_days: 21, model_order: 1, filter_dropouts: true, weight_settled: true, exclude_hills: true,
    min_cadence_spm: 130, manual_heat_offset_bpm: 10,
  };

  const num = (v) => typeof v === "number" && !Number.isNaN(v);
  // Compensated sum, as pandas uses, so that averages agree to the last digit.
  function sum(list) {
    let s = 0, c = 0;
    for (const v of list) { const y = v - c, t = s + y; c = t - s - y; s = t; }
    return s;
  }
  const mean = (list) => (list.length ? sum(list) / list.length : NaN);
  const std = (list, ddof) => { const m = mean(list); return Math.sqrt(sum(list.map((v) => (v - m) ** 2)) / (list.length - ddof)); };
  function median(list) {
    const s = list.filter(num).sort((a, b) => a - b), mid = s.length >> 1;
    return !s.length ? NaN : s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
  }
  const largest = (list) => list.reduce((a, b) => Math.max(a, b));
  const dot = (a, b) => sum(a.map((v, i) => v * b[i]));
  const average = (list, w) => dot(list, w) / sum(w);
  // np.round: halves go to the even digit of the scaled number.
  const npRound = (v, places) => { const k = 10 ** places, x = v * k, f = Math.floor(x), d = x - f; return (d > 0.5 || (d === 0.5 && f % 2 !== 0) ? f + 1 : f) / k; };
  function interp(x, xp, fp, left = fp[0], right = fp[fp.length - 1]) {
    if (Number.isNaN(x)) return NaN;
    if (x < xp[0]) return left;
    if (x > xp[xp.length - 1]) return right;
    let lo = 0, hi = xp.length - 1;
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (xp[mid] <= x) lo = mid; else hi = mid; }
    if (x >= xp[hi]) return fp[hi];
    return xp[hi] === xp[lo] ? fp[lo] : fp[lo] + ((x - xp[lo]) * (fp[hi] - fp[lo])) / (xp[hi] - xp[lo]);
  }
  const rollingMedian = (list, window, minCount) => list.map((_, i) => {
    const half = window >> 1, part = list.slice(Math.max(0, i - half), i + half + 1).filter(num);
    return part.length >= minCount ? median(part) : NaN;
  });
  // Fill gaps in a straight line by position; the ends stay empty.
  function fillInside(list) {
    const out = [...list];
    let last = -1;
    out.forEach((v, i) => {
      if (!num(v)) return;
      for (let j = last + 1; last >= 0 && j < i; j++) out[j] = out[last] + ((v - out[last]) * (j - last)) / (i - last);
      last = i;
    });
    return out;
  }

  // One saved run's readings -> cleaned, heart-rate-lagged, steady blocks. `raw` is Parquet.read's columns.
  function processRun(raw, settings, treadmillKmh) {
    const n = (raw.time || []).length;
    if (!n) return [];
    const order = [...Array(n).keys()].sort((a, b) => raw.time[a] - raw.time[b]);
    const col = (name) => order.map((i) => (raw[name] && raw[name][i] !== null && raw[name][i] !== undefined ? raw[name][i] : NaN));
    const time = col("time"), elapsed = col("elapsed_sec"), altitude = col("altitude_m"), distance = col("distance_m"), cadence = col("cadence_spm");
    let speed = col("speed_ms");
    // standing or walking readings keep the watch's speed, so they are still left out
    if (treadmillKmh) speed = speed.map((v) => (v < 1000 / 600 ? v : treadmillKmh / 3.6));
    const indoor = !col("lat").some(num) || !col("lon").some(num);
    const minSpeed = indoor ? 1000 / 600 : 1000 / settings.cutoff_pace_sec;
    const maxSpeed = 1000 / settings.fastest_pace_sec;
    const lag = Math.trunc(settings.hr_lag_sec), binSec = Math.trunc(settings.bin_sec);

    let hr = col("hr").map((v) => (v > 40 && v < 235 ? v : NaN));
    const hrMed = rollingMedian(hr, 15, 5);
    hr = hr.map((v, i) => (Math.abs(v - hrMed[i]) <= 20 ? v : NaN));
    const valid = [...Array(n).keys()].filter((i) => num(hr[i]));
    let aligned = hr;
    if (lag > 0 && valid.length >= 2) {
      const xp = valid.map((i) => elapsed[i]), fp = valid.map((i) => hr[i]);
      aligned = elapsed.map((t) => interp(t + lag, xp, fp, NaN, NaN));
    }
    const roll = settings.filter_dropouts && !indoor ? rollingMedian(speed, 9, 3) : null;
    let alt = null;
    if (settings.exclude_hills !== false && !indoor && altitude.filter(num).length > 30) alt = rollingMedian(fillInside(altitude), 15, 3);
    const keep = [];
    for (let i = 0; i < n; i++) {
      const drop = roll && roll[i] >= minSpeed && speed[i] < 0.72 * roll[i];
      let hilly = false;
      if (alt && i >= 10) {
        const run = distance[i] - distance[i - 10];
        if (run >= 20) hilly = Math.abs((alt[i] - alt[i - 10]) / run) > 0.05;
      }
      const cadOk = !num(cadence[i]) || cadence[i] >= settings.min_cadence_spm;
      if (elapsed[i] >= 90 && speed[i] >= minSpeed && speed[i] <= maxSpeed && aligned[i] >= 70 && aligned[i] <= 230 && !drop && !hilly && cadOk) keep.push(i);
    }
    if (!keep.length) return [];
    const runId = raw.run_id[order[0]], runDate = raw.run_date[order[0]];
    const row = (ids, hrValue, elapsedValue, speedValue, cadValue) => ({
      run_id: runId, run_date: runDate, time: time[ids[0]], elapsed_sec: elapsedValue,
      speed_ms: speedValue, hr: hrValue, cadence_spm: cadValue, is_indoor: indoor,
    });
    let rows;
    if (binSec > 1) {
      const bins = new Map();
      for (const i of keep) {
        const b = Math.floor(elapsed[i] / binSec);
        if (!bins.has(b)) bins.set(b, []);
        bins.get(b).push(i);
      }
      rows = [...bins].sort((a, b) => a[0] - b[0]).map(([, ids]) => ({
        ...row(ids, mean(ids.map((i) => aligned[i])), mean(ids.map((i) => elapsed[i])), median(ids.map((i) => speed[i])), median(ids.map((i) => cadence[i]))),
        n_pts: ids.length,
      })).filter((r) => r.speed_ms >= minSpeed && r.n_pts >= Math.max(2, Math.floor(binSec / 5)));
    } else {
      rows = keep.map((i) => ({ ...row([i], aligned[i], elapsed[i], speed[i], cadence[i]), n_pts: 1 }));
    }
    for (const r of rows) r.speed_kmh = r.speed_ms * 3.6;
    const steady = rows.map((r, i) => !i || (Math.abs(r.speed_kmh - rows[i - 1].speed_kmh) <= 0.8 && r.hr - rows[i - 1].hr >= -4));
    if (steady.filter(Boolean).length >= 6) rows = rows.filter((_, i) => steady[i]);
    return rows;
  }

  // Small linear equations (1 or 2 unknowns here).
  function solve(A, b) {
    if (b.length === 1) return [b[0] / A[0][0]];
    const det = A[0][0] * A[1][1] - A[0][1] * A[1][0];
    return [(b[0] * A[1][1] - A[0][1] * b[1]) / det, (A[0][0] * b[1] - b[0] * A[1][0]) / det];
  }
  const groupSum = (codes, values, R) => { const out = Array(R).fill(0); codes.forEach((c, i) => (out[c] += values[i])); return out; };

  // Weighted least squares with one free starting level per run. X is a list of columns.
  function withinRunLs(y, X, codes, R, w, ridge, target) {
    let wFit = [...w], beta, resid, sw, yb, Xb, Xd;
    for (let pass = 0; pass < 3; pass++) {
      sw = groupSum(codes, wFit, R).map((v) => Math.max(v, 1e-9));
      yb = groupSum(codes, y.map((v, i) => v * wFit[i]), R).map((v, r) => v / sw[r]);
      Xb = X.map((col) => groupSum(codes, col.map((v, i) => v * wFit[i]), R).map((v, r) => v / sw[r]));
      const yd = y.map((v, i) => v - yb[codes[i]]);
      Xd = X.map((col, j) => col.map((v, i) => v - Xb[j][codes[i]]));
      const weighted = Xd.map((col) => col.map((v, i) => v * wFit[i]));
      const A = weighted.map((col, j) => Xd.map((other, k) => dot(col, other) + (j === k ? ridge[j] : 0)));
      beta = solve(A, weighted.map((col, j) => dot(col, yd) + ridge[j] * target[j]));
      resid = yd.map((v, i) => v - beta.reduce((a, b, j) => a + b * Xd[j][i], 0));
      const mad = Math.max(1.4826 * median(resid.map(Math.abs)), 1.5);
      wFit = w.map((v, i) => v * (Math.abs(resid[i]) <= 1.5 * mad ? 1 : (1.5 * mad) / Math.max(Math.abs(resid[i]), 1e-9)));
    }
    return {
      beta, resid, wFit,
      a: yb.map((v, r) => v - beta.reduce((s, b, j) => s + b * Xb[j][r], 0)),
      sxx: sum(Xd[0].map((v, i) => v * v * wFit[i])),
    };
  }

  // Best never-falling line through the points (pool adjacent violators).
  function isotonic(y, w) {
    const blocks = [];
    y.forEach((v, i) => {
      let b = { s: v * w[i], w: w[i], n: 1 };
      while (blocks.length && blocks[blocks.length - 1].s / blocks[blocks.length - 1].w >= b.s / b.w) {
        const a = blocks.pop();
        b = { s: a.s + b.s, w: a.w + b.w, n: a.n + b.n };
      }
      blocks.push(b);
    });
    return blocks.flatMap((b) => Array(b.n).fill(b.s / b.w));
  }

  function fitHrSpeedModel(rows, order = 1, weightSettled = true, halfLifeDays = 21) {
    rows = (rows || []).filter((r) => num(r.speed_kmh) && num(r.hr));
    if (rows.length < 6 || std(rows.map((r) => r.speed_kmh), 1) < 1e-4) return null;
    const x = rows.map((r) => r.speed_kmh), y = rows.map((r) => r.hr), tMin = rows.map((r) => r.elapsed_sec / 60);
    const ids = [...new Set(rows.map((r) => String(r.run_id)))], at = new Map(ids.map((id, i) => [id, i]));
    const codes = rows.map((r) => at.get(String(r.run_id)));
    const R = ids.length, n = x.length;

    // Recency: each run's influence halves every halfLifeDays
    const runT = Array(R).fill(Infinity);
    rows.forEach((r, i) => (runT[codes[i]] = Math.min(runT[codes[i]], r.time)));
    const newest = Math.max(...runT);
    const rec = runT.map((t) => 0.5 ** ((newest - t) / 86400 / Math.max(halfLifeDays, 1)));
    const settled = weightSettled && largest(tMin) > 3; // not Math.max(...): "Raw points" makes these lists huge
    let w = tMin.map((t, i) => (settled ? 0.15 + 0.85 * (1 - Math.exp(-Math.max(0, t - 1.5) / 5)) : 1) * (0.3 + 0.7 * rec[codes[i]]));
    const wMean = mean(w);
    w = w.map((v) => v / wMean);

    let { beta, a, resid, wFit, sxx } = withinRunLs(y, [x], codes, R, w, [PRIOR_STRENGTH], [PRIOR_SLOPE]);
    let slope = beta[0], constrained = false;
    if (!(slope >= 4 && slope <= 20)) {
      slope = PRIOR_SLOPE;
      constrained = true;
      const sw = groupSum(codes, w, R).map((v) => Math.max(v, 1e-9));
      a = groupSum(codes, y.map((v, i) => w[i] * (v - slope * x[i])), R).map((v, r) => v / sw[r]);
      resid = y.map((v, i) => v - slope * x[i] - a[codes[i]]);
      wFit = w;
    }
    const priorShare = PRIOR_STRENGTH / (sxx + PRIOR_STRENGTH);
    const nR = groupSum(codes, codes.map(() => 1), R);
    const Wr = rec.map((v, r) => v * Math.min(nR[r], 60));
    const aPool = dot(Wr, a) / sum(Wr);
    const tau = R >= 3 ? Math.max(Math.sqrt(dot(Wr, a.map((v) => (v - aPool) ** 2)) / sum(Wr)), 1.5) : 3;
    const dof = Math.max(n - R - 1, 1);
    const sWithin = Math.max(Math.sqrt((dot(wFit, resid.map((v) => v * v)) / sum(wFit)) * n / dof), 1);
    const yAvg = average(y, w);
    const ssRes = dot(w, y.map((v, i) => (v - slope * x[i] - a[codes[i]]) ** 2));
    const ssTot = dot(w, y.map((v) => (v - yAvg) ** 2));

    const runIntercepts = {};
    ids.forEach((id, r) => {
      const own = rows.filter((_, i) => codes[i] === r);
      runIntercepts[id] = { a: a[r], n: nR[r], time: runT[r], v_mean: mean(own.map((o) => o.speed_kmh)), hr_mean: mean(own.map((o) => o.hr)) };
    });
    const model = {
      order: 1, baseline_sd: ((R >= 3 ? tau : 4) * Math.sqrt(sum(Wr.map((v) => v * v)))) / sum(Wr),
      coeffs: [slope, aPool], constrained: constrained || priorShare > 0.6, prior_share: priorShare,
      iso_v: null, iso_hr: null, drift_bpm_per_min: 0, t_ref_min: 0, n, n_runs: R, dof,
      r2: ssTot > 0 ? 1 - ssRes / ssTot : 0, s_err: Math.sqrt(sWithin ** 2 + tau ** 2), s_within: sWithin, tau, t_crit: 1,
      x_mean: average(x, w), sxx: sxx + PRIOR_STRENGTH, v_min: x.reduce((a, b) => Math.min(a, b)), v_max: largest(x),
      run_intercepts: runIntercepts, is_calibration: false,
    };

    if (order === 4 && std(tMin, 0) > 1) {
      const f = withinRunLs(y, [x, tMin], codes, R, w, [PRIOR_STRENGTH, 1e-6], [PRIOR_SLOPE, 0]);
      const b1 = f.beta[0], b2 = Math.min(Math.max(f.beta[1], -0.5), 1.5);
      if (b1 >= 4 && b1 <= 20) {
        const tRef = average(tMin, w);
        Object.assign(model, { order: 4, coeffs: [b1, dot(Wr, f.a) / sum(Wr) + b2 * tRef], drift_bpm_per_min: b2, t_ref_min: tRef });
      }
    } else if (order === 2 && sxx > 150 && new Set(x.map((v) => npRound(v, 1))).size >= 6) {
      const x0 = 11, xc = x.map((v) => v - x0);
      const f = withinRunLs(y, [xc, xc.map((v) => v * v)], codes, R, w, [PRIOR_STRENGTH, 5], [PRIOR_SLOPE, 0]);
      const [b1, b2] = f.beta, a2 = dot(Wr, f.a) / sum(Wr);
      const c = [b2, b1 - 2 * b2 * x0, a2 - b1 * x0 + b2 * x0 ** 2];
      const lo = model.v_min, step = (model.v_max - lo) / 11;
      if ([...Array(12).keys()].every((i) => 2 * c[0] * (i === 11 ? model.v_max : lo + i * step) + c[1] >= 3)) Object.assign(model, { order: 2, coeffs: c });
    } else if (order === 3 && n >= 60) {
      const yAdj = y.map((v, i) => v - (a[codes[i]] - aPool));
      const idx = [...Array(n).keys()].sort((i, j) => x[i] - x[j]);
      const fitted = isotonic(idx.map((i) => yAdj[i]), idx.map((i) => w[i]));
      const groups = new Map();
      idx.forEach((i, k) => {
        const v = npRound(x[i], 2);
        if (!groups.has(v)) groups.set(v, []);
        groups.get(v).push(fitted[k]);
      });
      const vs = [...groups.keys()].sort((p, q) => p - q);
      if (vs.length >= 4) Object.assign(model, { order: 3, iso_v: vs, iso_hr: vs.map((v) => mean(groups.get(v))) });
    }
    return model;
  }

  // Python's pd.to_numeric(errors="coerce")
  const toNumber = (v) => (typeof v === "number" ? v : typeof v === "boolean" ? Number(v) : typeof v === "string" && v.trim() !== "" ? Number(v) : NaN);

  function fitCalibrationModel(calPoints, targetEnv = "Outdoor", manualHeatOffset = 10) {
    const pts = (calPoints || [])
      .map((p) => ({ x: toNumber(p.speed_kmh), y: toNumber(p.hr), env: p.env, date: p.date }))
      .filter((p) => p.env !== null && p.env !== undefined && p.x >= 4 && p.x <= 26 && p.y >= 70 && p.y <= 230);
    if (pts.length < 2) return null;
    const x = pts.map((p) => p.x), y = pts.map((p) => p.y), n = pts.length;
    const out = pts.map((p) => (String(p.env).toLowerCase().includes("out") ? 1 : 0));
    const hasIn = out.includes(0), hasOut = out.includes(1);
    let constrained = false, empirical = false, b1, heat, b0In, yHat, dof;
    const anchored = (side) => mean(y.map((v, i) => v - PRIOR_SLOPE * x[i]).filter((_, i) => out[i] === side));

    if (hasIn && hasOut) {
      empirical = true;
      const mx = [0, 1].map((s) => mean(x.filter((_, i) => out[i] === s)));
      const my = [0, 1].map((s) => mean(y.filter((_, i) => out[i] === s)));
      const dx = x.map((v, i) => v - mx[out[i]]), spread = dot(dx, dx);
      if (n >= 4 && spread > 1e-20) { // the speeds differ within at least one place
        b1 = dot(dx, y.map((v, i) => v - my[out[i]])) / spread;
        b0In = my[0] - b1 * mx[0];
        heat = my[1] - b1 * mx[1] - b0In;
        if (!(b1 >= 4 && b1 <= 20)) {
          constrained = true;
          b1 = PRIOR_SLOPE;
          b0In = anchored(0);
          heat = anchored(1) - anchored(0);
        }
        dof = Math.max(n - 3, 1);
      } else {
        constrained = true;
        b1 = PRIOR_SLOPE;
        b0In = anchored(0);
        heat = anchored(1) - b0In;
        dof = Math.max(n - 2, 1);
      }
      yHat = x.map((v, i) => b1 * v + heat * out[i] + b0In);
    } else {
      heat = Number(manualHeatOffset);
      const mx = mean(x), my = mean(y);
      let b0;
      if (std(x, 0) > 0.3 && n >= 3) {
        const dx = x.map((v) => v - mx);
        b1 = dot(dx, y.map((v) => v - my)) / dot(dx, dx);
        b0 = my - b1 * mx;
        if (!(b1 >= 4 && b1 <= 20)) { constrained = true; b1 = PRIOR_SLOPE; b0 = my - b1 * mx; }
      } else {
        constrained = true;
        b1 = PRIOR_SLOPE;
        b0 = my - b1 * mx;
      }
      b0In = hasIn ? b0 : b0 - heat;
      yHat = x.map((v) => b1 * v + b0);
      dof = Math.max(n - 2, 1);
    }

    const b0Out = b0In + heat, my = mean(y);
    const ssRes = sum(y.map((v, i) => (v - yHat[i]) ** 2)), ssTot = sum(y.map((v) => (v - my) ** 2));
    const tested = pts.filter((_, i) => (out[i] === 1) === (targetEnv === "Outdoor"));
    const envTested = tested.length > 0;
    const days = envTested && calPoints.some((p) => "date" in p)
      ? new Set(tested.map((p) => p.date).filter((d) => d !== null && d !== undefined)).size : 1;
    const mx = mean(x);
    return {
      order: 1, coeffs: [b1, targetEnv === "Outdoor" ? b0Out : b0In], b0_indoor: b0In, b0_outdoor: b0Out,
      heat_offset_bpm: heat, heat_empirical: empirical,
      baseline_sd: Math.sqrt(4 ** 2 / Math.max(days, 1) + (envTested ? 0 : 5 ** 2)), env_tested: envTested, target_env: targetEnv,
      constrained, prior_share: constrained ? 1 : 0, iso_v: null, iso_hr: null, drift_bpm_per_min: 0, t_ref_min: 0,
      n, n_runs: n, dof, r2: ssTot > 0 ? 1 - ssRes / ssTot : 1,
      s_err: n > 2 ? Math.max(Math.sqrt(ssRes / dof), 4) : 5, t_crit: 1, x_mean: mx,
      sxx: Math.max(sum(x.map((v) => (v - mx) ** 2)), 1), v_min: Math.min(...x), v_max: Math.max(...x),
      run_intercepts: {}, is_calibration: true,
    };
  }

  // Two-sided p-value of Student's t for a whole number of degrees of freedom (exact finite series).
  function tTwoSided(t, dof) {
    const angle = Math.atan(Math.abs(t) / Math.sqrt(dof)), c2 = Math.cos(angle) ** 2, odd = dof % 2;
    let term = odd ? Math.cos(angle) : 1, total = dof > 1 ? term : 0;
    for (let k = odd ? 3 : 2; k <= dof - 2; k += 2) { term *= (c2 * (k - 1)) / k; total += term; }
    const inside = odd ? (2 / Math.PI) * (angle + Math.sin(angle) * total) : Math.sin(angle) * total;
    return 1 - inside;
  }
  function tQuantile95(dof) { // the t that leaves 5% above it
    let lo = 0, hi = 100;
    for (let i = 0; i < 100; i++) { const mid = (lo + hi) / 2; if (tTwoSided(mid, dof) > 0.1) lo = mid; else hi = mid; }
    return lo;
  }

  // The runner's own heat cost: each outdoor run's level against its dew point.
  function fitHeatModel(model, metaById, halfLifeDays) {
    if (!model || !model.run_intercepts) return null;
    const d = [];
    for (const [id, info] of Object.entries(model.run_intercepts)) {
      let wx = (metaById[id] || {}).weather || {};
      if (typeof wx === "string") wx = JSON.parse(wx);
      if (wx.dew_c === null || wx.dew_c === undefined || !num(info.time)) continue;
      d.push({ dew: Number(wx.dew_c), a: info.a, n: Math.min(info.n, 60), t: info.time });
    }
    if (d.length < 6 || std(d.map((r) => r.dew), 1) < 0.8) return null;
    const dew = d.map((r) => r.dew), a = d.map((r) => r.a), w = d.map((r) => r.n);
    const mx = average(dew, w), my = average(a, w);
    const sxx = sum(dew.map((v, i) => w[i] * (v - mx) ** 2));
    const slope = sum(dew.map((v, i) => w[i] * (v - mx) * (a[i] - my))) / sxx;
    const intercept = my - slope * mx;
    const newest = Math.max(...d.map((r) => r.t));
    const recW = d.map((r, i) => w[i] * 0.5 ** ((newest - r.t) / 86400 / Math.max(halfLifeDays, 1)));
    const md = mean(dew), ma = mean(a);
    const r = dot(dew.map((v) => v - md), a.map((v) => v - ma)) / Math.sqrt(sum(dew.map((v) => (v - md) ** 2)) * sum(a.map((v) => (v - ma) ** 2)));
    const dof = d.length - 2;
    const s2 = sum(a.map((v, i) => w[i] * (v - slope * dew[i] - intercept) ** 2)) / dof / mean(w);
    const se = Math.sqrt(Math.max((s2 * mean(w)) / sxx, 0));
    const p = se > 0 ? tTwoSided(slope / se, dof) : 1;
    const t90 = tQuantile95(dof);
    return {
      se, p, lo90: slope - t90 * se, hi90: slope + t90 * se, slope_bpm_per_c: Math.min(Math.max(slope, 0), 3),
      raw_slope: slope, dew_ref: dot(recW, dew) / sum(recW), n: d.length, r, intercept,
    };
  }

  function predictHrFromSpeed(model, v) {
    const hr = model.order === 3 && model.iso_v ? interp(v, model.iso_v, model.iso_hr) : model.coeffs.reduce((acc, c) => acc * v + c, 0);
    const lev = 1 / Math.max(model.n, 1) + (v - model.x_mean) ** 2 / Math.max(model.sxx, 1e-6);
    const half = model.t_crit * Math.sqrt(model.s_err ** 2 * (1 + lev) + (model.baseline_sd || 0) ** 2);
    return [hr, hr - half, hr + half];
  }

  function predictSpeedFromHr(model, target) {
    const none = [null, null, null];
    const s = Math.hypot(model.s_err, model.baseline_sd || 0);
    if (model.order === 3 && model.iso_v) {
      const hrs = model.iso_hr, vs = model.iso_v, top = hrs[hrs.length - 1];
      if (target < hrs[0] || target > top) return none;
      const lo = interp(Math.max(hrs[0], target - s), hrs, vs), hi = interp(Math.min(top, target + s), hrs, vs);
      return [interp(target, hrs, vs), Math.min(lo, hi), Math.max(lo, hi)];
    }
    const c = model.coeffs;
    if (model.order === 1 || model.order === 4) {
      const [slope, icpt] = c;
      if (Math.abs(slope) < 1e-5) return none;
      const mid = (target - icpt) / slope;
      const lev = 1 / Math.max(model.n, 1) + (mid - model.x_mean) ** 2 / Math.max(model.sxx, 1e-6);
      const half = (model.t_crit * Math.sqrt(s ** 2 + model.s_err ** 2 * lev)) / Math.abs(slope);
      return [mid, mid - half, mid + half];
    }
    const [a, b] = c, cc = c[2] - target;
    let roots;
    if (a === 0) roots = b === 0 ? [] : [-cc / b];
    else {
      const disc = b * b - 4 * a * cc;
      if (disc < 0) roots = Math.sqrt(-disc) / (2 * Math.abs(a)) < 1e-6 ? [-b / (2 * a)] : [];
      else {
        const q = -0.5 * (b + (b < 0 ? -1 : 1) * Math.sqrt(disc));
        roots = q === 0 ? [0] : [q / a, cc / q];
      }
    }
    const real = roots.filter((r) => r >= 4 && r <= 26);
    if (!real.length) return none;
    const mid = real.reduce((best, r) => (Math.abs(r - model.x_mean) < Math.abs(best - model.x_mean) ? r : best));
    const local = Math.max(Math.abs(2 * a * mid + b), 1);
    return [mid, Math.max(4, mid - s / local), Math.min(26, mid + s / local)];
  }

  // A copy of a model with its heart-rate level moved by bpm (heat adjustment).
  function shiftModel(model, bpm) {
    const coeffs = [...model.coeffs];
    coeffs[coeffs.length - 1] += bpm;
    return { ...model, coeffs, iso_hr: model.iso_hr ? model.iso_hr.map((v) => v + bpm) : model.iso_hr };
  }

  // [css class, dot, title, message]
  function assessModelConfidence(model) {
    const s = model.s_err, span = model.v_max - model.v_min;
    if (model.is_calibration) {
      if (model.env_tested === false) {
        const where = model.target_env.toLowerCase();
        return ["conf-low", "●", `No ${where} test yet`, `Moved from your other tests with a guessed heat offset, so it can be well off. Add 2–3 ${where} stages in Calibrate.`];
      }
      if (model.n >= 4 && model.heat_empirical && !model.constrained && s <= 5) return ["conf-high", "●", "High confidence (calibrated)", "Built from settled step-test stages in both air-con and outdoor heat."];
      if (model.n >= 3 && !model.constrained) {
        return ["conf-med", "●", "Good calibration", model.heat_empirical ? "Solid fit across the speeds you tested." : "Add 2–3 outdoor track stages in Calibrate to measure your real heat cost."];
      }
      return ["conf-med", "●", "Starter calibration", "Add 3–4 stages from easy to hard in Calibrate (with at least two speeds per environment) to sharpen every zone."];
    }
    if (model.constrained) {
      return ["conf-low", "●", "Physics-assisted estimate", `Your runs barely change pace, so the slope leans on a typical ${pyFixed(PRIOR_SLOPE, 0)} bpm per km/h. One run with clear pace steps (a progression run or a step test) will personalise it.`];
    }
    const runs = model.n_runs;
    if (runs < 3) return ["conf-low", "●", "Early estimate", `Built from only ${runs} run${runs > 1 ? "s" : ""}, so your day-to-day swing is still a guess. It firms up from 3 runs.`];
    if (s <= 6 && model.n >= 60) return ["conf-high", "●", "High confidence", `Consistent response across ${runs} runs (typical day-to-day swing ±${pyFixed(s, 0)} bpm).`];
    if (s <= 9.5 && model.n >= 25) return ["conf-med", "●", "Moderate confidence", `Day-to-day swing is ±${pyFixed(s, 0)} bpm (heat, sleep, fatigue). More runs, or a step test, will narrow the windows.`];
    return ["conf-low", "●", "Rough estimate", `Few runs or a lot of scatter (±${pyFixed(s, 0)} bpm over a ${pyFixed(span, 1)} km/h range). Keep logging steady runs.`];
  }

  function buildHrZones(hrMax, hrRest) {
    const hrr = Math.max(hrMax - hrRest, 40);
    return [
      ["Z1", "Recovery", "Very easy shuffle, active recovery", 0.5, 0.6, "#7C8A99"],
      ["Z2", "Aerobic Base", "Conversational, builds the engine", 0.6, 0.7, "#5BB5E8"],
      ["Z3", "Tempo", "Steady and rhythmic, short sentences", 0.7, 0.8, "#6FD39A"],
      ["Z4", "Threshold", "Comfortably hard, 20–40 min race effort", 0.8, 0.9, "#F2B84B"],
      ["Z5", "VO₂ Max", "All-out, 2.4 km and hard intervals", 0.9, 1.0, "#F0624D"],
    ].map(([code, name, feel, lo, hi, color]) => {
      const lo_bpm = pyRound(hrRest + lo * hrr), hi_bpm = code === "Z5" ? hrMax : pyRound(hrRest + hi * hrr) - 1;
      return { code, name, feel, lo_bpm, hi_bpm, mid_bpm: pyRound(0.5 * (lo_bpm + hi_bpm)), color };
    });
  }
  function zoneForHr(zones, hr) {
    if (hr < zones[0].lo_bpm) return null;
    const r = pyRound(hr);
    return zones.find((z) => z.lo_bpm <= r && r <= z.hi_bpm) || zones[zones.length - 1];
  }

  // The model for running outdoors or indoors, and the cleaned blocks it was fitted to.
  function modelForEnv(clean, envKey, settings) {
    let rows = clean.filter((r) => r.is_indoor === (envKey === "Indoor"));
    if (!rows.length) return [null, rows];
    const cutoff = rows.reduce((m, r) => Math.max(m, r.time), -Infinity) - MODEL_LOOKBACK_DAYS * 86400;
    const recent = rows.filter((r) => r.time >= cutoff);
    if (recent.length >= 6) rows = recent;
    return [fitHrSpeedModel(rows, Number(settings.model_order), Boolean(settings.weight_settled), Number(settings.half_life_days)), rows];
  }

  const api = { DEFAULTS, processRun, fitHrSpeedModel, fitCalibrationModel, fitHeatModel, tTwoSided, tQuantile95, predictHrFromSpeed, predictSpeedFromHr, shiftModel, assessModelConfidence, buildHrZones, zoneForHr, modelForEnv };
  if (typeof module !== "undefined") module.exports = api;
  else window.Model = api;
})();
