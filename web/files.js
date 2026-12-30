// Reads watch files (.fit, .tcx, .gpx) and writes the app's run files and backup. The reading follows
// app.py's parse_workout_bytes and _finalize_parsed_df line by line; tests/test_web_watch.py compares them.
"use strict";
(function () {
  const MAX_UPLOAD_MB = 60;
  const RAW_COLS = ["run_id", "file_name", "run_date", "time", "elapsed_sec", "distance_m", "altitude_m", "hr", "speed_ms", "cadence_spm", "watts", "lat", "lon"];
  const TEXT_COLS = ["run_id", "file_name", "run_date"];
  const SPORTS = ("generic running cycling transition fitness_equipment swimming basketball soccer tennis american_football training walking "
    + "cross_country_skiing alpine_skiing snowboarding rowing mountaineering hiking multisport paddling flying e_biking motorcycling boating "
    + "driving golf hang_gliding horseback_riding hunting fishing inline_skating rock_climbing sailing ice_skating sky_diving snowshoeing "
    + "snowmobiling stand_up_paddleboarding surfing wakeboarding water_skiing kayaking rafting windsurfing kitesurfing tactical jumpmaster "
    + "boxing floor_climbing baseball").split(" ");
  Object.assign(SPORTS, { 53: "diving", 62: "hiit", 64: "racket", 65: "wheelchair_push_walk", 66: "wheelchair_push_run", 67: "meditation",
    69: "disc_golf", 71: "cricket", 72: "rugby", 73: "hockey", 74: "lacrosse", 75: "volleyball", 76: "water_tubing", 77: "wakesurfing",
    80: "mixed_martial_arts", 82: "snorkeling", 83: "dance", 84: "jump_rope", 254: "all" });

  const Runs = typeof module !== "undefined" ? require("./runs.js") : window.Runs;
  const fixed = (v, places) => Number(Runs.pyFixed(v, places)); // Python's round()
  const num = (v) => typeof v === "number" && !Number.isNaN(v);

  // ---------- FIT ----------
  // size, how to read it, and the value that means "nothing recorded"
  const BASE = {
    0: [1, "getUint8", 0xff], 1: [1, "getInt8", 0x7f], 2: [1, "getUint8", 0xff], 3: [2, "getInt16", 0x7fff], 4: [2, "getUint16", 0xffff],
    5: [4, "getInt32", 0x7fffffff], 6: [4, "getUint32", 0xffffffff], 8: [4, "getFloat32", null], 9: [8, "getFloat64", null],
    10: [1, "getUint8", 0], 11: [2, "getUint16", 0], 12: [4, "getUint32", 0], 13: [1, "getUint8", 0xff],
  };

  function fitRows(bytes) {
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const rows = [];
    let sport = null, at = 0;
    const need = (n) => { if (at + n > bytes.length) throw new Error("file truncated or damaged"); };
    while (at < bytes.length) { // a file can hold several FIT files end to end
      need(12);
      const head = bytes[at];
      if (head < 12 || String.fromCharCode(...bytes.subarray(at + 8, at + 12)) !== ".FIT") throw new Error("not a FIT file");
      const end = at + head + view.getUint32(at + 4, true);
      if (end + 2 > bytes.length) throw new Error("file truncated or damaged");
      at += head;
      const defs = {};
      let lastTime = null;
      while (at < end) {
        const h = bytes[at++];
        if (!(h & 0x80) && h & 0x40) { // a definition: which fields the following records hold
          need(5);
          const little = bytes[at + 1] === 0;
          const def = { little, global: view.getUint16(at + 2, little), fields: [], extra: 0 };
          const count = bytes[at + 4];
          at += 5;
          need(count * 3);
          for (let i = 0; i < count; i++, at += 3) def.fields.push([bytes[at], bytes[at + 1], bytes[at + 2] & 0x1f]);
          if (h & 0x20) { // developer fields are skipped
            need(1);
            const extras = bytes[at++];
            need(extras * 3);
            for (let i = 0; i < extras; i++, at += 3) def.extra += bytes[at + 1];
          }
          defs[h & 0x0f] = def;
          continue;
        }
        const def = defs[h & 0x80 ? (h >> 5) & 3 : h & 0x0f];
        if (!def) throw new Error("damaged FIT file");
        const values = {};
        for (const [field, size, base] of def.fields) {
          need(size);
          const type = BASE[base];
          if (type && size === type[0]) {
            const v = view[type[1]](at, def.little);
            if (v !== type[2] && !Number.isNaN(v)) values[field] = v;
          }
          at += size;
        }
        need(def.extra);
        at += def.extra;
        if (values[253] !== undefined) lastTime = values[253];
        else if (h & 0x80 && lastTime !== null) { // short form: only the last 5 bits of the time are stored
          lastTime += ((h & 0x1f) - (lastTime % 32) + 32) % 32;
          values[253] = lastTime;
        }
        if (def.global === 18 && sport === null && values[5] !== undefined) sport = SPORTS[values[5]] || String(values[5]);
        if (def.global !== 20) continue;
        const ts = values[253];
        if (ts === undefined || ts < 0x10000000) continue;
        if (values[8] !== undefined && values[5] === undefined) throw new Error("this old kind of FIT file can't be read here; use the current app");
        const scaled = (field, by, off = 0) => (values[field] === undefined ? NaN : values[field] / by - off);
        const either = (a, b, by, off) => (values[a] !== undefined ? scaled(a, by, off) : scaled(b, by, off));
        const semi = 180 / 2 ** 31;
        rows.push({
          time: (ts + 631065600) * 1e6,
          hr: scaled(3, 1),
          distance_m: scaled(5, 100),
          altitude_m: either(78, 2, 5, 500),
          lat: scaled(0, 1) * semi,
          lon: scaled(1, 1) * semi,
          speed_ms: either(73, 6, 1000),
          cadence_raw: values[4] === undefined ? NaN : values[4] + (values[53] === undefined ? 0 : values[53] / 128),
          watts: scaled(7, 1),
        });
      }
      at = end + 2; // checksum
    }
    if (!rows.length) throw new Error("no workout records in this FIT file");
    return { rows, sport };
  }

  // ---------- TCX and GPX ----------
  function unescapeXml(s) {
    return s.replace(/&([^&;]*;)?/g, (whole, name) => {
      const known = { "amp;": "&", "lt;": "<", "gt;": ">", "quot;": '"', "apos;": "'" }[name];
      if (known) return known;
      const code = /^#(x[0-9a-fA-F]+|\d+);$/.exec(name || "");
      if (!code) throw new Error("unsupported or corrupted file (bad & sign)");
      return String.fromCodePoint(Number("0" + code[1]));
    });
  }

  function parseXml(text) {
    const bad = () => new Error("unsupported or corrupted file (broken XML)");
    const token = /<!\[CDATA\[([\s\S]*?)\]\]>|<!--[\s\S]*?-->|<\?[\s\S]*?\?>|<!DOCTYPE[^>]*>|<\/([^\s<>]+)\s*>|<([^\s/<>!?]+)((?:\s+[^\s=/<>]+\s*=\s*(?:"[^"<]*"|'[^'<]*'))*)\s*(\/?)>|([^<]+)/y;
    const top = { tag: "", kids: [], text: "" }, stack = [top];
    let at = 0;
    while (at < text.length) {
      token.lastIndex = at;
      const m = token.exec(text);
      if (!m) throw bad();
      at = token.lastIndex;
      const [, cdata, closing, opening, attrs, empty, words] = m;
      const node = stack[stack.length - 1];
      if (opening) {
        const child = { tag: opening, attrs: {}, kids: [], text: "" };
        for (const a of attrs.matchAll(/([^\s=]+)\s*=\s*(?:"([^"]*)"|'([^']*)')/g)) child.attrs[a[1]] = unescapeXml(a[2] ?? a[3]);
        node.kids.push(child);
        if (!empty) stack.push(child);
      } else if (closing) {
        if (stack.length < 2 || node.tag !== closing) throw bad();
        stack.pop();
      } else if (words !== undefined || cdata !== undefined) {
        if (stack.length === 1) { if (cdata !== undefined || words.trim()) throw bad(); }
        else if (!node.kids.length) node.text += cdata !== undefined ? cdata : unescapeXml(words);
      }
    }
    if (stack.length !== 1 || top.kids.length !== 1) throw bad();
    return top.kids[0];
  }

  function* walk(node) {
    yield node;
    for (const kid of node.kids) yield* walk(kid);
  }
  // Python's findtext: "a/b" is a child of a child; anywhere=true is ".//a/b".
  function find(node, path, anywhere) {
    const [first, ...rest] = path.split("/");
    let found = [];
    if (anywhere) { for (const n of walk(node)) if (n !== node && n.tag === first) found.push(n); }
    else found = node.kids.filter((k) => k.tag === first);
    for (const tag of rest) found = found.flatMap((n) => n.kids.filter((k) => k.tag === tag));
    return found[0] || null;
  }
  const words = (node, path, anywhere) => find(node, path, anywhere)?.text ?? null;
  const float = (s) => (s === null || s === undefined || !s.trim() ? NaN : Number(s.trim()));

  // Microseconds since 1970. A time with no zone is UTC, as app.py reads it.
  function isoTime(s) {
    const m = /^\s*(\d{4})-?(\d\d)-?(\d\d)(?:[T ](\d\d)(?::?(\d\d)(?::?(\d\d)(?:\.(\d+))?)?)?)?\s*(Z|[+-]\d\d(?::?\d\d)?)?\s*$/.exec(s);
    if (!m) return NaN;
    const [, y, mo, d, h = 0, mi = 0, sec = 0, frac = "", zone = "Z"] = m;
    const ms = Date.UTC(+y, mo - 1, +d, +h, +mi, +sec);
    if (new Date(ms).getUTCDate() !== +d || mo > 12 || h > 23 || mi > 59 || sec > 59) return NaN;
    const shift = zone === "Z" ? 0 : (zone[0] === "-" ? -1 : 1) * (Number(zone.slice(1, 3)) * 60 + Number(zone.slice(3).replace(":", "") || 0));
    return (ms - shift * 60000) * 1000 + Number(frac.slice(0, 6).padEnd(6, "0"));
  }

  function xmlRows(bytes) {
    const text = new TextDecoder().decode(bytes).replace(/^[﻿ \t\r\n]+/, "")
      .replace(/\sxmlns(:\w+)?="[^"]+"/g, "").replace(/\s\w+:schemaLocation="[^"]+"/g, "")
      .replace(/\sxsi:type="[^"]*"/g, "").replace(/<(\/?)\w+:/g, "<$1");
    const root = parseXml(text);
    const all = [...walk(root)];
    const gpx = root.tag.toLowerCase().endsWith("gpx") || all.some((n) => n !== root && n.tag === "trkpt");
    const rows = [];
    let sport = null;
    if (gpx) {
      sport = words(root, "trk/type", true) || null;
      for (const tp of all.filter((n) => n.tag === "trkpt")) {
        const time = words(tp, "time");
        if (!time) continue;
        rows.push({
          time: isoTime(time), hr: float(words(tp, "hr", true)), distance_m: NaN, altitude_m: float(words(tp, "ele")),
          lat: float(tp.attrs.lat), lon: float(tp.attrs.lon), speed_ms: float(words(tp, "speed", true)), cadence_raw: float(words(tp, "cad", true)),
          watts: float(words(tp, "PowerInWatts", true) || words(tp, "power", true) || words(tp, "watts", true)),
        });
      }
    } else {
      const activity = all.find((n) => n !== root && n.tag === "Activity");
      sport = activity?.attrs.Sport ?? null;
      for (const tp of all.filter((n) => n.tag === "Trackpoint")) {
        const time = words(tp, "Time");
        if (!time) continue;
        rows.push({
          time: isoTime(time), hr: float(words(tp, "HeartRateBpm/Value")), distance_m: float(words(tp, "DistanceMeters")),
          altitude_m: float(words(tp, "AltitudeMeters")), lat: float(words(tp, "Position/LatitudeDegrees")),
          lon: float(words(tp, "Position/LongitudeDegrees")), speed_ms: float(words(tp, "Speed", true)),
          cadence_raw: float(words(tp, "RunCadence", true) || words(tp, "Cadence")), watts: float(words(tp, "Watts", true)),
        });
      }
    }
    if (!rows.length) throw new Error("no trackpoints found");
    return { rows, sport };
  }

  // ---------- the figures ----------
  const mean = (list) => {
    let total = 0, n = 0;
    for (const v of list) if (num(v)) { total += v; n++; }
    return n ? total / n : NaN;
  };
  const median = (list) => {
    const s = [...list].sort((a, b) => a - b), mid = s.length >> 1;
    return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
  };
  const forwardFill = (list) => { let last = NaN; return list.map((v) => (num(v) ? (last = v) : last)); };
  // Straight lines across gaps that have a value on both sides, filling at most `limit` cells of each gap.
  function interpolate(list, limit = Infinity) {
    const out = [...list];
    let last = -1;
    list.forEach((v, i) => {
      if (!num(v)) return;
      if (last >= 0) for (let j = last + 1; j < i && j - last <= limit; j++) out[j] = list[last] + ((v - list[last]) * (j - last)) / (i - last);
      last = i;
    });
    return out;
  }
  function haversine(lat1, lon1, lat2, lon2) {
    const rad = (d) => (d * Math.PI) / 180;
    const a = Math.sin(rad(lat2 - lat1) / 2) ** 2 + Math.cos(rad(lat1)) * Math.cos(rad(lat2)) * Math.sin(rad(lon2 - lon1) / 2) ** 2;
    return 2 * 6371000 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  }
  function climb(altitude, threshold = 2) {
    const a = altitude.filter(num);
    let gain = 0, ref = a[0];
    for (const v of a.slice(1)) {
      if (v - ref >= threshold) { gain += v - ref; ref = v; }
      else if (v < ref) ref = v;
    }
    return gain;
  }

  // Python's isoformat() of a UTC time.
  const isoformat = (us) => {
    const part = ((us % 1e6) + 1e6) % 1e6;
    return new Date((us - part) / 1000).toISOString().slice(0, 19) + (part ? "." + String(part).padStart(6, "0") : "") + "+00:00";
  };

  function finalize(input, fileName, hash, sport) {
    const rows = input.filter((r) => num(r.time)).sort((a, b) => a.time - b.time).filter((r, i, all) => !i || r.time !== all[i - 1].time);
    const n = rows.length;
    if (n < 20) throw new Error("too few data points (is this a workout file?)");
    const col = (name) => rows.map((r) => (num(r[name]) ? r[name] : NaN));
    const time = col("time"), lat = col("lat"), lon = col("lon"), hr = col("hr"), altitude = col("altitude_m");
    let distance = col("distance_m"), speed = col("speed_ms");
    const dt = time.map((t, i) => Math.max(i ? (t - time[i - 1]) / 1e6 : 1, 0.2));
    const elapsed = time.map((t) => (t - time[0]) / 1e6);

    const hasGps = lat.filter(num).length > 0.2 * n;
    const hasDist = distance.filter(num).length > 0.2 * n && distance.reduce((a, v) => (v > a ? v : a), -Infinity) > 50;
    let step;
    if (hasDist) {
      let top = 0;
      const dist = forwardFill(distance).map((v) => (top = Math.max(top, num(v) ? v : 0)));
      // repeated values are gaps between updates; a long flat stretch is a real stop
      distance = forwardFill(interpolate(dist.map((v, i) => (!i || v - dist[i - 1] > 0 ? v : NaN)), 5));
      step = distance.map((v, i) => (i ? Math.max(v - distance[i - 1], 0) || 0 : 0));
    } else if (hasGps) {
      const la = interpolate(lat), lo = interpolate(lon);
      let total = 0;
      step = la.map((v, i) => {
        const d = i ? haversine(la[i - 1], lo[i - 1], v, lo[i]) || 0 : 0;
        return d / dt[i] < 12 ? d : 0; // GPS jumps
      });
      distance = step.map((d) => (total += d));
    } else {
      step = Array(n).fill(NaN);
      distance = Array(n).fill(NaN);
    }

    const rate = step.map((d, i) => d / dt[i]);
    const derived = rate.map((_, i) => mean(rate.slice(Math.max(0, i - 2), i + 3)));
    const own = speed.filter((v) => v > 0.5), fromDistance = derived.filter((v) => v > 0.5);
    if (!own.length) speed = derived;
    else if (fromDistance.length) {
      const ratio = median(own) / median(fromDistance);
      if (ratio > 1.8 || ratio < 0.55) speed = derived; // COROS / Strava indoor speed-unit bug
    }

    let cadence = col("cadence_raw");
    const real = cadence.filter((v) => v > 0);
    if (real.length && median(real) < 115) cadence = cadence.map((v) => v * 2);

    const start = time[0];
    const stamp = new Date(start / 1000).toISOString().slice(0, 19).replace(/[-:]/g, "") + "Z";
    const runId = `${stamp}_${hash.slice(0, 8)}`, runDate = Runs.sgDate(new Date(start / 1000).toISOString());
    const same = (v) => Array(n).fill(v);
    const columns = {
      run_id: same(runId), file_name: same(fileName), run_date: same(runDate), time, elapsed_sec: elapsed,
      distance_m: distance, altitude_m: altitude, hr, speed_ms: speed, cadence_spm: cadence, watts: col("watts"), lat, lon,
    };

    const beats = hr.filter((v) => v > 30 && v < 240), known = distance.filter(num);
    const fix = lat.findIndex((v, i) => num(v) && num(lon[i]));
    const meta = {
      run_id: runId, file_hash: hash, file_name: fileName, sport: (sport || "running").toLowerCase(),
      start_time_utc: isoformat(start), run_date: runDate, duration_sec: fixed(elapsed[n - 1], 1),
      distance_m: known.length ? fixed(known[known.length - 1], 1) : 0, raw_points: n, is_indoor: !hasGps,
      avg_hr: beats.length ? fixed(mean(beats), 1) : null, max_hr: beats.length ? Math.trunc(beats.reduce((a, b) => Math.max(a, b))) : null,
      elev_gain_m: altitude.some(num) ? fixed(climb(altitude), 1) : null,
      start_lat: fix < 0 ? null : fixed(lat[fix], 4), start_lon: fix < 0 ? null : fixed(lon[fix], 4), weather: null,
    };
    return { columns, meta };
  }

  async function gunzip(bytes) {
    const limit = MAX_UPLOAD_MB * 1024 * 1024, parts = [];
    let size = 0;
    try {
      const reader = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip")).getReader();
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        size += value.length;
        if (size > limit) { reader.cancel(); break; } // stop early rather than unpack a huge file
        parts.push(value);
      }
    } catch { throw new Error("damaged compressed file"); }
    if (size > limit) throw new Error(`file larger than ${MAX_UPLOAD_MB} MB once unpacked`);
    return join(parts);
  }

  // One watch file -> { columns, meta }, as app.py's parse_workout_bytes.
  async function parseWorkout(bytes, fileName) {
    if (bytes.length > MAX_UPLOAD_MB * 1024 * 1024) throw new Error(`file larger than ${MAX_UPLOAD_MB} MB`);
    if (bytes[0] === 0x1f && bytes[1] === 0x8b) {
      bytes = await gunzip(bytes);
      if (fileName.toLowerCase().endsWith(".gz")) return parseWorkout(bytes, fileName.slice(0, -3));
    }
    const fit = fileName.toLowerCase().endsWith(".fit") || String.fromCharCode(...bytes.subarray(8, 12)) === ".FIT";
    const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
    const hash = [...digest.slice(0, 8)].map((b) => b.toString(16).padStart(2, "0")).join("");
    const { rows, sport } = fit ? fitRows(bytes) : xmlRows(bytes);
    return finalize(rows, fileName, hash, sport);
  }

  // ---------- writing run files ----------
  function join(parts) {
    const out = new Uint8Array(parts.reduce((a, p) => a + p.length, 0));
    let at = 0;
    for (const p of parts) { out.set(p, at); at += p.length; }
    return out;
  }
  const utf8 = new TextEncoder();
  const varint = (n, out) => { while (n >= 128) { out.push((n % 128) | 128); n = Math.floor(n / 128); } out.push(n); return out; };
  const zigzag = (n, out) => varint(n >= 0 ? n * 2 : -n * 2 - 1, out);

  // Parquet describes itself in Thrift's "compact" form. A struct is a list of [field, type, value].
  const I32 = 5, I64 = 6, TEXT = 8, LIST = 9, STRUCT = 12, BOOL = 1;
  function thriftValue(type, v, out) {
    if (type === I32 || type === I64) zigzag(v, out);
    else if (type === TEXT) { const b = utf8.encode(v); varint(b.length, out); for (const x of b) out.push(x); }
    else if (type === STRUCT) thriftStruct(v, out);
    else if (type === LIST) {
      const [kind, items] = v;
      if (items.length < 15) out.push((items.length << 4) | kind);
      else { out.push(0xf0 | kind); varint(items.length, out); }
      for (const item of items) thriftValue(kind, item, out);
    }
  }
  function thriftStruct(fields, out = []) {
    let last = 0;
    for (const [id, type, v] of fields) {
      out.push(((id - last) << 4) | (type === BOOL ? (v ? 1 : 2) : type)); // field numbers here are never more than 15 apart
      last = id;
      if (type !== BOOL) thriftValue(type, v, out);
    }
    out.push(0);
    return out;
  }

  // columns: {name: values}, in RAW_COLS order. time is in microseconds since 1970; an empty cell is NaN or null.
  // Writes what pandas reads back as app.py's own run files: text, UTC times and decimals, uncompressed.
  function writeParquet(columns) {
    const rows = columns[RAW_COLS[0]].length;
    const parts = [utf8.encode("PAR1")], chunks = [], schema = [[[4, TEXT, "schema"], [5, I32, RAW_COLS.length]]];
    let offset = 4;
    for (const name of RAW_COLS) {
      const type = TEXT_COLS.includes(name) ? 6 : name === "time" ? 2 : 5; // text, int64, double
      const element = [[1, I32, type], [3, I32, 1], [4, TEXT, name]];
      if (type === 6) element.push([6, I32, 0], [10, STRUCT, [[1, STRUCT, []]]]);
      if (type === 2) element.push([6, I32, 10], [10, STRUCT, [[8, STRUCT, [[1, BOOL, true], [2, STRUCT, [[2, STRUCT, []]]]]]]]);
      schema.push(element);

      const filled = columns[name].filter((v) => v !== null && v !== undefined && !Number.isNaN(v));
      const groups = Math.ceil(rows / 8), levels = varint((groups << 1) | 1, []), bits = new Uint8Array(groups);
      columns[name].forEach((v, i) => { if (v !== null && v !== undefined && !Number.isNaN(v)) bits[i >> 3] |= 1 << (i & 7); });
      const levelBytes = join([Uint8Array.from(levels), bits]);
      const length = new Uint8Array(4);
      new DataView(length.buffer).setUint32(0, levelBytes.length, true);
      let values;
      if (type === 6) {
        values = join(filled.flatMap((s) => {
          const b = utf8.encode(s), n = new Uint8Array(4);
          new DataView(n.buffer).setUint32(0, b.length, true);
          return [n, b];
        }));
      } else {
        values = new Uint8Array(filled.length * 8);
        const view = new DataView(values.buffer);
        filled.forEach((v, i) => (type === 2 ? view.setBigInt64(i * 8, BigInt(Math.round(v)), true) : view.setFloat64(i * 8, v, true)));
      }
      const body = join([length, levelBytes, values]);
      const header = Uint8Array.from(thriftStruct([[1, I32, 0], [2, I32, body.length], [3, I32, body.length],
        [5, STRUCT, [[1, I32, rows], [2, I32, 0], [3, I32, 3], [4, I32, 3]]]]));
      const size = header.length + body.length;
      chunks.push({ size, chunk: [[2, I64, offset], [3, STRUCT, [[1, I32, type], [2, LIST, [I32, [0, 3]]], [3, LIST, [TEXT, [name]]],
        [4, I32, 0], [5, I64, rows], [6, I64, size], [7, I64, size], [9, I64, offset]]]] });
      parts.push(header, body);
      offset += size;
    }
    const footer = Uint8Array.from(thriftStruct([[1, I32, 1], [2, LIST, [STRUCT, schema]], [3, I64, rows],
      [4, LIST, [STRUCT, [[[1, LIST, [STRUCT, chunks.map((c) => c.chunk)]], [2, I64, chunks.reduce((a, c) => a + c.size, 0)], [3, I64, rows]]]]],
      [6, TEXT, "running-lab web"]]));
    const length = new Uint8Array(4);
    new DataView(length.buffer).setUint32(0, footer.length, true);
    return join([...parts, footer, length, utf8.encode("PAR1")]);
  }

  // Run files already saved, read back into columns for the all-runs file in the backup.
  function stack(tables) {
    const out = Object.fromEntries(RAW_COLS.map((c) => [c, []]));
    for (const t of tables) {
      const n = (t.time || []).length;
      for (const c of RAW_COLS) for (let i = 0; i < n; i++) {
        const v = t[c] ? t[c][i] : null;
        out[c].push(c === "time" && v !== null ? Math.round(v * 1e6) : v);
      }
    }
    return out;
  }

  // ---------- the backup ----------
  const CRC = Uint32Array.from({ length: 256 }, (_, n) => { for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1; return n >>> 0; });
  const crc32 = (bytes) => { let c = 0xffffffff; for (const b of bytes) c = CRC[(c ^ b) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
  function le(...pairs) {
    const out = new Uint8Array(pairs.reduce((a, p) => a + p[0], 0)), view = new DataView(out.buffer);
    let at = 0;
    for (const [size, v] of pairs) { if (size === 2) view.setUint16(at, v, true); else view.setUint32(at, v, true); at += size; }
    return out;
  }
  // files: [[name, bytes]]. Stored without compression.
  function zip(files) {
    const body = [], index = [];
    let offset = 0;
    for (const [name, data] of files) {
      const n = utf8.encode(name), crc = crc32(data);
      const common = [[2, 20], [2, 0x800], [2, 0], [2, 0], [2, 0x21], [4, crc], [4, data.length], [4, data.length], [2, n.length], [2, 0]];
      const local = join([le([4, 0x04034b50], ...common), n, data]);
      index.push(join([le([4, 0x02014b50], [2, 20], ...common, [2, 0], [2, 0], [2, 0], [4, 0], [4, offset]), n]));
      body.push(local);
      offset += local.length;
    }
    const listing = join(index);
    return join([...body, listing, le([4, 0x06054b50], [2, 0], [2, 0], [2, files.length], [2, files.length], [4, listing.length], [4, offset], [2, 0])]);
  }

  // JSON the way Python writes it: decimals keep their ".0".
  const DECIMALS = /("(?:distance_m|duration_sec|avg_hr|elev_gain_m|start_lat|start_lon|treadmill_kmh|temp_c|rh_pct|dew_c|speed_kmh|hr|manual_heat_offset_bpm)": -?\d+)(?=,?\n)/g;
  const json = (v) => JSON.stringify(v, null, 2).replace(DECIMALS, "$1.0");

  // ---------- step test ----------
  // The stages of a step-test run, as app.py's render_calibrate. readings come from Runs.points().
  function stages(readings, { warmup, count, length, trim }) {
    const t = readings.elapsed_sec.map((s) => s / 60), out = [];
    for (let k = 0; k < count; k++) {
      const t0 = warmup + k * length, from = t0 + Math.min(trim, length - 0.5), to = t0 + length;
      const ids = t.map((_, i) => i).filter((i) => t[i] >= from && t[i] <= to);
      const beat = ids.filter((i) => num(readings.hr[i]));
      if (!beat.length) continue;
      const speeds = ids.map((i) => readings.speed_kmh[i]).filter(num);
      const x = beat.map((i) => t[i]), y = beat.map((i) => readings.hr[i]), mx = mean(x), my = mean(y);
      const spread = x.reduce((a, v) => a + (v - mx) ** 2, 0);
      const drift = beat.length >= 5 && spread > 0 ? x.reduce((a, v, i) => a + (v - mx) * (y[i] - my), 0) / spread : NaN;
      out.push({
        label: `S${k + 1} (${Runs.pyFixed(from, 1)}–${Runs.pyFixed(to, 1)}m)`, from, to,
        speed: fixed(speeds.length ? median(speeds) : 10, 2), hr: fixed(my, 1),
        drift: num(drift) ? fixed(drift, 2) : null, settled: num(drift) && Math.abs(drift) <= 1,
      });
    }
    return out;
  }

  // One saved calibration stage, with the fields app.py writes.
  const calPoint = (date, env, speed, hr, note) => ({ date, env, speed_kmh: fixed(speed, 2), pace: Runs.paceStr(speed > 0 ? 3600 / speed : NaN), hr: fixed(hr, 1), note });

  const api = { MAX_UPLOAD_MB, RAW_COLS, parseWorkout, writeParquet, stack, zip, crc32, isoformat, json, stages, calPoint };
  if (typeof module !== "undefined") module.exports = api;
  else window.Files = api;
})();
