// Adds a Strava export (.zip) or a Hevy export (.csv) to the history database. The reading follows app.py's
// read_strava_export, import_strava_zip, parse_hevy_csv and import_hevy; tests/test_web_imports.py compares them.
// Each import makes a whole new database from the old one, so one that fails leaves the old one as it was.
"use strict";
(function () {
  const node = typeof module !== "undefined";
  const Files = node ? require("./files.js") : window.Files;
  const Runs = node ? require("./runs.js") : window.Runs;
  const Sqlite = node ? require("./sqlite.js") : window.Sqlite;

  // ---------- CSV ----------
  // Rows of cells; blank lines are left out, as pandas does.
  function parseCsv(bytes) {
    let text;
    try { text = new TextDecoder("utf-8", { fatal: true }).decode(bytes); } // drops a leading BOM
    catch { throw new Error("not a readable CSV file (not UTF-8 text)"); }
    const rows = [];
    let row = [], cell = "", quoted = false;
    const endCell = () => { row.push(cell); cell = ""; };
    const endRow = () => { endCell(); if (row.length > 1 || row[0].trim() !== "") rows.push(row); row = []; };
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (quoted) {
        if (c !== '"') cell += c;
        else if (text[i + 1] === '"') { cell += '"'; i++; }
        else quoted = false;
      } else if (c === '"' && cell === "") quoted = true;
      else if (c === ",") endCell();
      else if (c === "\n" || c === "\r") { if (c === "\r" && text[i + 1] === "\n") i++; endRow(); }
      else cell += c;
    }
    if (quoted) throw new Error("not a readable CSV file (a quote is never closed)");
    if (cell !== "" || row.length) endRow();
    if (!rows.length) throw new Error("not a readable CSV file (it is empty)");
    if (rows.some((r) => r.length > rows[0].length)) throw new Error("not a readable CSV file (a line has too many columns)");
    return rows;
  }

  // What pandas reads as "nothing there".
  const BLANK = new Set(["", "#N/A", "#N/A N/A", "#NA", "-1.#IND", "-1.#QNAN", "-NaN", "-nan", "1.#IND", "1.#QNAN", "<NA>", "N/A", "NA", "NULL", "NaN", "None", "n/a", "nan", "null"]);
  const NUMBER = /^\s*[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?\s*$/;

  // One column by name (the first of that name: Strava repeats some), as numbers if every filled cell is one.
  function column(rows, name, forceNumber) {
    const at = rows[0].indexOf(name);
    const cells = rows.slice(1).map((r) => (at < 0 || r[at] === undefined || BLANK.has(r[at]) ? null : r[at]));
    const numbers = forceNumber || cells.every((v) => v === null || NUMBER.test(v));
    return numbers ? cells.map((v) => (v !== null && NUMBER.test(v) ? Number(v) : null)) : cells;
  }

  // The SQL type pandas would give a column.
  const typeOf = (values) => (values.some((v) => typeof v === "string") ? "TEXT"
    : values.length && values.every((v) => Number.isInteger(v)) ? "INTEGER" : "REAL");

  // A table made from objects, replacing whatever had that name.
  function table(name, columns, rows) {
    const types = columns.map((c) => c.type || typeOf(rows.map((r) => r[c.name] ?? null)));
    const named = columns.map((c, i) => ({ name: c.name, type: types[i] }));
    return { name, sql: Sqlite.createSql(name, named), records: rows.map((r) => Sqlite.encodeRow(columns.map((c) => r[c.name]), types)) };
  }

  const replaced = (tables, fresh) => (tables.some((t) => t.name === fresh.name)
    ? tables.map((t) => (t.name === fresh.name ? fresh : t)) : [...tables, fresh]);

  // ---------- Hevy ----------
  const HEVY_REQUIRED_COLS = ["title", "start_time", "exercise_title", "set_index", "set_type", "weight_kg", "reps", "distance_km", "duration_seconds", "rpe"];
  const HEVY_NUMBERS = ["weight_kg", "reps", "distance_km", "duration_seconds", "rpe"];
  const MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"];

  // "8 Dec 2026, 18:17" (older exports) or "Dec 13, 2026, 5:35 PM" (newer ones) -> "2026-12-08 18:17:00".
  function hevyTime(text) {
    const old = /^(\d{1,2}) ([a-z]{3}) (\d{4}), (\d{1,2}):(\d\d)$/i.exec(text);
    const now = /^([a-z]+) (\d{1,2}), (\d{4}), (\d{1,2}):(\d\d) ([ap]m)$/i.exec(text);
    let day, month, year, hour, minute;
    if (old) {
      [, day, month, year, hour, minute] = old;
    } else if (now) {
      [, month, day, year, hour, minute] = now;
      if (+hour < 1 || +hour > 12) return null;
      hour = (+hour % 12) + (now[6].toLowerCase() === "pm" ? 12 : 0);
    } else return null;
    const m = MONTHS.findIndex((full) => month.toLowerCase() === full || month.toLowerCase() === full.slice(0, 3));
    if (m < 0 || new Date(Date.UTC(+year, m, +day)).getUTCDate() !== +day || +hour > 23 || +minute > 59) return null;
    const two = (v) => String(v).padStart(2, "0");
    return `${year}-${two(m + 1)}-${two(+day)} ${two(+hour)}:${two(+minute)}:00`;
  }

  // Hevy export -> {columns, rows}: one row per set, oldest workout first. Blank numbers stay blank.
  function parseHevy(bytes) {
    const rows = parseCsv(bytes), head = rows[0];
    if (rows[rows.length - 1].length !== head.length) throw new Error("the file is cut off at the end. Export it from Hevy again.");
    const missing = HEVY_REQUIRED_COLS.filter((c) => !head.includes(c));
    if (missing.length) throw new Error(`not a Hevy export (missing columns: ${missing.join(", ")})`);
    if (rows.length < 2) throw new Error("there are no workouts in this file");
    const names = [...new Set(head)];
    const values = names.map((c) => column(rows, c, HEVY_NUMBERS.includes(c)));
    const seen = new Set(), out = [];
    for (let i = 0; i < rows.length - 1; i++) {
      const row = Object.fromEntries(names.map((c, j) => [c, values[j][i]]));
      const written = String(rows[i + 1][head.indexOf("start_time")] ?? "").trim();
      const start = hevyTime(written);
      if (!start) throw new Error(`unrecognised date: '${written}'`);
      row.start_time = start;
      row.date = start.slice(0, 10);
      const key = JSON.stringify([start, row.exercise_title, row.set_index]);
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(row);
    }
    out.sort(byStart);
    return { columns: [...names.filter((c) => c !== "date"), "date"], rows: out };
  }
  const byStart = (a, b) => (a.start_time < b.start_time ? -1 : a.start_time > b.start_time ? 1 : 0);

  // old: the database now (bytes) or null. A workout already stored is replaced, never added again.
  function hevy(old, bytes) {
    const fresh = parseHevy(bytes);
    const db = old && Sqlite.open(old);
    const stored = (db?.table("lifting_sets") || []).map((r) => ({ ...r, start_time: String(r.start_time).replace("T", " ").slice(0, 19) }));
    const known = new Set(stored.map((r) => r.start_time)), coming = new Set(fresh.rows.map((r) => r.start_time));
    const added = [...coming].filter((t) => !known.has(t)).length;
    const columns = [...new Set([...(db?.columns("lifting_sets") || []).map((c) => c.name), ...fresh.columns])];
    const rows = [...stored.filter((r) => !coming.has(r.start_time)), ...fresh.rows].sort(byStart);
    const sets = table("lifting_sets", columns.map((name) => ({ name, type: name === "start_time" ? "TIMESTAMP" : null })), rows);
    return { bytes: Sqlite.build(replaced(db ? db.dump() : [], sets)), message: `Hevy: ${added} new workout(s).` };
  }

  // ---------- zip ----------
  // The list of files in a zip. Only the parts asked for are read, so photos in an export stay on the phone.
  async function openZip(blob) {
    const bad = () => new Error("not a readable .zip file");
    const slice = async (from, to) => new Uint8Array(await blob.slice(from, to).arrayBuffer());
    const view = (b) => new DataView(b.buffer, b.byteOffset, b.byteLength);
    const from = Math.max(0, blob.size - 65557), tail = await slice(from, blob.size), t = view(tail);
    let end = tail.length - 22;
    while (end >= 0 && t.getUint32(end, true) !== 0x06054b50) end--;
    if (end < 0) throw bad();
    const count = t.getUint16(end + 10, true), size = t.getUint32(end + 12, true), start = t.getUint32(end + 16, true);
    const tooBig = () => new Error("this zip is too big to read here; use the current app");
    if (count === 0xffff || start === 0xffffffff) throw tooBig();
    const list = await slice(start, start + size), l = view(list);
    const files = new Map();
    for (let i = 0, at = 0; i < count; i++) {
      if (at + 46 > list.length || l.getUint32(at, true) !== 0x02014b50) throw bad();
      const nameLength = l.getUint16(at + 28, true);
      const file = {
        flags: l.getUint16(at + 8, true), method: l.getUint16(at + 10, true), crc: l.getUint32(at + 16, true),
        packed: l.getUint32(at + 20, true), size: l.getUint32(at + 24, true), offset: l.getUint32(at + 42, true),
      };
      if (file.packed === 0xffffffff || file.offset === 0xffffffff) throw tooBig();
      files.set(new TextDecoder().decode(list.subarray(at + 46, at + 46 + nameLength)), file);
      at += 46 + nameLength + l.getUint16(at + 30, true) + l.getUint16(at + 32, true);
    }

    async function read(name) {
      const f = files.get(name);
      if (f.flags & 1) throw new Error("the zip is locked with a password");
      if (f.method !== 0 && f.method !== 8) throw new Error("the zip is packed in a way that can't be read here");
      const head = await slice(f.offset, f.offset + 30);
      if (head.length < 30 || view(head).getUint32(0, true) !== 0x04034b50) throw bad();
      const data = f.offset + 30 + view(head).getUint16(26, true) + view(head).getUint16(28, true);
      let out = await slice(data, data + f.packed);
      if (f.method === 8) {
        const parts = [];
        let length = 0;
        try {
          const reader = new Blob([out]).stream().pipeThrough(new DecompressionStream("deflate-raw")).getReader();
          for (;;) {
            const { done, value } = await reader.read();
            if (done) break;
            length += value.length;
            if (length > f.size) { reader.cancel(); break; } // bigger than it says: stop unpacking
            parts.push(value);
          }
        } catch { throw bad(); }
        if (length !== f.size) throw bad();
        out = new Uint8Array(length);
        let at = 0;
        for (const p of parts) { out.set(p, at); at += p.length; }
      }
      if (Files.crc32(out) !== f.crc) throw new Error("the zip file is damaged");
      return out;
    }
    return { files, read };
  }

  // ---------- Strava ----------
  const RUN_COLUMNS = [["run_id", "TEXT"], ["file_hash", "TEXT"], ["file_name", "TEXT"], ["sport", "TEXT"], ["start_time_utc", "TEXT"],
    ["run_date", "TEXT"], ["duration_sec", "REAL"], ["distance_m", "REAL"], ["raw_points", "INTEGER"], ["is_indoor", "INTEGER"],
    ["avg_hr", "REAL"], ["max_hr", null], ["elev_gain_m", "REAL"], ["start_lat", "REAL"], ["start_lon", "REAL"], ["weather", "TEXT"]]
    .map(([name, type]) => ({ name, type }));
  const POINT_COLUMNS = Files.RAW_COLS.map((name) => ({ name, type: name === "time" ? "TIMESTAMP" : ["run_id", "file_name", "run_date"].includes(name) ? "TEXT" : "REAL" }));
  const sqlTime = (us) => Files.isoformat(us).replace("T", " ");
  const pause = () => new Promise((yes) => setTimeout(yes, 0)); // lets the page show how far it has got

  // old: the database now (bytes) or null. zip: the export, as a File or Blob. Runs already stored are skipped.
  async function strava(old, zip, progress = () => {}) {
    const archive = await openZip(zip);
    if (!archive.files.has("activities.csv")) throw new Error("this is not a Strava export (no activities.csv inside)");
    const rows = parseCsv(await archive.read("activities.csv"));
    const wanted = ["Activity Date", "Activity Type", "Distance", "Filename"];
    const missing = wanted.filter((c) => !rows[0].includes(c));
    if (missing.length) throw new Error(`activities.csv has no ${missing.join(", ")} column`);
    const cells = Object.fromEntries(wanted.map((c) => [c, column(rows, c)]));
    const listed = rows.slice(1).map((_, i) => Object.fromEntries(wanted.map((c) => [c, cells[c][i]])));

    const db = old && Sqlite.open(old);
    const stored = db?.table("runs") || [];
    const pointNames = (db?.columns("trackpoints") || POINT_COLUMNS).map((c) => ({ name: c.name, type: c.type }));
    const pointTypes = pointNames.map((c) => c.type || "REAL");

    const seen = [], fresh = [];
    let failed = 0, total = 0;
    for (const [i, row] of listed.entries()) {
      if (!String(row["Activity Type"]).toLowerCase().includes("run")) continue;
      const path = String(row.Filename ?? ""), name = /^activities\/([^/\\]+)$/.exec(path)?.[1];
      if (!name || !archive.files.has(path)) continue;
      progress(`Reading activity ${i + 1} of ${listed.length}…`);
      await pause();
      total += archive.files.get(path).size;
      if (archive.files.get(path).size > Files.MAX_UPLOAD_MB * 1024 * 1024 || total > 1024 ** 3) throw new Error("the export unpacks to more than this app can handle");
      const bytes = await archive.read(path);
      let run;
      try { run = await Files.parseWorkout(bytes, name); }
      catch { failed++; continue; }
      if (Runs.findDuplicate(run.meta, seen)) continue;
      seen.push(run.meta);
      if (Runs.findDuplicate(run.meta, stored)) continue;
      const c = run.columns;
      const points = c.time.map((t, j) => Sqlite.encodeRow(pointNames.map(({ name: k }) => (!c[k] ? null : k === "time" ? sqlTime(t) : c[k][j])), pointTypes));
      fresh.push({ meta: run.meta, points });
    }
    fresh.sort((a, b) => (a.meta.start_time_utc < b.meta.start_time_utc ? -1 : a.meta.start_time_utc > b.meta.start_time_utc ? 1 : 0));

    progress("Putting the history together…");
    await pause();
    let tables = replaced(db ? db.dump() : [], table("strava_listed", wanted.map((name) => ({ name })), listed));
    if (fresh.length) {
      // Added after what is there, in the columns that are there, as app.py does.
      const append = (name, columns, records) => {
        const was = tables.find((t) => t.name === name);
        tables = replaced(tables, was ? { ...was, records: was.records.concat(records) } : { name, sql: Sqlite.createSql(name, columns), records });
      };
      const metas = fresh.map((f) => ({ ...f.meta, weather: f.meta.weather && JSON.stringify(f.meta.weather) }));
      const runColumns = (db?.columns("runs") || RUN_COLUMNS).map((c) => ({ name: c.name, type: c.type || typeOf(metas.map((m) => m[c.name] ?? null)) }));
      append("runs", runColumns, metas.map((m) => Sqlite.encodeRow(runColumns.map((c) => m[c.name]), runColumns.map((c) => c.type))));
      append("trackpoints", pointNames, fresh.flatMap((f) => f.points));
    }
    return {
      bytes: Sqlite.build(tables),
      message: `Strava: ${fresh.length} new run(s), ${seen.length - fresh.length} already stored, ${failed} unreadable.`,
    };
  }

  const api = { parseCsv, parseHevy, hevy, strava };
  if (node) module.exports = api;
  else window.Imports = api;
})();
