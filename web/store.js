// What this browser has saved, laid over the app's files. Store.fetch() answers like fetch(), so the rest of
// the page reads added runs, settings and calibration stages as if they were in the folder.
// The folder's own files are never written. A run file saved here is added once and never rewritten.
"use strict";
(function () {
  const DATA = "sample/ian/";
  let opening = null;

  const wait = (request) => new Promise((yes, no) => { request.onsuccess = () => yes(request.result); request.onerror = () => no(request.error); });

  function open() {
    return (opening ||= new Promise((yes, no) => {
      const request = indexedDB.open("running-lab", 1);
      request.onupgradeneeded = () => {
        request.result.createObjectStore("runs", { keyPath: "id" }); // {id, meta, bytes}
        request.result.createObjectStore("docs"); // settings, calibration, removed, edits
      };
      request.onsuccess = () => yes(request.result);
      request.onerror = () => { opening = null; no(request.error); };
    }));
  }

  // Runs one change as a single transaction: all of it is saved, or none of it.
  async function change(work) {
    const db = await open();
    return new Promise((yes, no) => {
      const t = db.transaction(["runs", "docs"], "readwrite");
      t.oncomplete = () => yes();
      t.onabort = () => no(t.error || new Error("the browser would not save it"));
      work(t.objectStore("runs"), t.objectStore("docs"));
    });
  }
  const read = async (name, key) => {
    const store = (await open()).transaction(name).objectStore(name);
    return wait(key === undefined ? store.getAll() : store.get(key));
  };
  const doc = async (key, fallback) => (await read("docs", key)) ?? fallback;

  async function folder(name, options) {
    return fetch(DATA + name, { cache: "no-store", ...options });
  }
  async function folderIndex() {
    const res = await folder("runs_meta.json");
    if (res.status === 404) return [];
    if (!res.ok) throw new Error("runs_meta.json could not be read");
    return res.json();
  }

  // runs_meta.json as this browser sees it.
  async function index() {
    const [theirs, mine, removed, edits] = await Promise.all([folderIndex(), read("runs"), doc("removed", []), doc("edits", {})]);
    const here = new Set(mine.map((r) => r.id));
    return [...theirs.filter((m) => !removed.includes(m.run_id) && !here.has(m.run_id)), ...mine.map((r) => r.meta)]
      .map((m) => ({ ...m, ...edits[m.run_id] }))
      .sort((a, b) => (a.start_time_utc < b.start_time_utc ? -1 : a.start_time_utc > b.start_time_utc ? 1 : 0));
  }

  const answer = (body) => new Response(body);

  async function get(url, options) {
    if (!url.startsWith(DATA) || typeof indexedDB === "undefined") return fetch(url, options);
    const name = url.slice(DATA.length);
    if (name === "runs_meta.json") return answer(JSON.stringify(await index()));
    if (name === "history.db" || name === "user_settings.json" || name === "calibration.json") {
      const saved = await doc(name, null);
      if (saved === null) return fetch(url, options);
      return answer(name === "history.db" ? saved : JSON.stringify(saved));
    }
    const run = /^runs\/(.+)\.parquet$/.exec(name);
    if (run) {
      const id = decodeURIComponent(run[1]);
      const mine = await read("runs", id);
      if (mine) return answer(mine.bytes);
      if ((await doc("removed", [])).includes(id)) return new Response(null, { status: 404 });
    }
    return fetch(url, options);
  }

  // items: [{meta, bytes}]. A run the folder already holds is only brought back, not written again.
  async function addRuns(items) {
    const [theirs, removed, edits] = await Promise.all([folderIndex(), doc("removed", []), doc("edits", {})]);
    const fresh = [], back = new Set();
    for (const item of items) {
      const id = item.meta.run_id;
      const there = theirs.some((m) => m.run_id === id) && (await folder(`runs/${encodeURIComponent(id)}.parquet`, { method: "HEAD" })).ok;
      back.add(id);
      delete edits[id];
      if (!there) fresh.push({ id, meta: item.meta, bytes: item.bytes });
    }
    await change((runs, docs) => {
      for (const r of fresh) runs.add(r); // add, not put: a saved run is never overwritten
      docs.put(removed.filter((id) => !back.has(id)), "removed");
      docs.put(edits, "edits");
    });
  }

  async function deleteRuns(ids) {
    const removed = new Set([...(await doc("removed", [])), ...ids]);
    await change((runs, docs) => {
      for (const id of ids) runs.delete(id);
      docs.put([...removed], "removed");
    });
  }

  // Changes to a run's details (its weather). The run file itself is left alone.
  async function updateMeta(updates) {
    const edits = await doc("edits", {});
    for (const [id, fields] of Object.entries(updates)) edits[id] = { ...edits[id], ...fields };
    await change((runs, docs) => docs.put(edits, "edits"));
  }

  const save = (name, value) => change((runs, docs) => docs.put(value, name));

  // ---------- your real data ----------
  // With real data (window.REAL, sent by serve.py or online/worker.js) nothing is kept in this browser: reads
  // and saves go to that server, and a save needs the passcode. It is asked for once, and forgotten when the tab is closed.
  const CODE = "running-lab:passcode";
  let historyVersion = "", turn = Promise.resolve();
  const lastRead = { "user_settings.json": {}, "calibration.json": [] };

  // A box of our own, because the browser's prompt() shows the passcode as it is typed. null: cancelled.
  function askPasscode() {
    const box = document.createElement("dialog");
    box.id = "passcode";
    box.innerHTML = '<form method="dialog"><label class="field">Passcode (needed to save)<input type="password" autocomplete="current-password" required autofocus></label>'
      + '<button class="glass wide" value="ok">Save</button><button class="glass wide" value="" formnovalidate>Cancel</button></form>';
    document.body.append(box);
    box.showModal();
    return new Promise((done) => box.addEventListener("close", () => {
      done(box.returnValue === "ok" ? box.querySelector("input").value : null);
      box.remove();
    }));
  }

  async function post(what, body) {
    const code = sessionStorage.getItem(CODE) ?? await askPasscode();
    if (code === null) throw new Error("nothing is saved without the passcode");
    let res;
    // The online server takes about 100 saves a minute and each run file is one, so a big import waits its turn.
    for (let tries = 0; ; tries++) {
      res = await fetch("api/save/" + what, { method: "POST",
        headers: { "Content-Type": "application/json", "X-Passcode": encodeURIComponent(code) }, body: JSON.stringify(body) });
      if (res.status !== 429 || tries === 8) break;
      await new Promise((done) => setTimeout(done, 15000));
    }
    const out = await res.json().catch(() => ({}));
    if (res.status === 401) sessionStorage.removeItem(CODE);
    if (!res.ok) throw new Error(out.message || "the server did not answer");
    sessionStorage.setItem(CODE, code);
    real.said = out.message;
    return out;
  }
  // one save at a time, so they land in the order they were made
  const send = (what, body) => (turn = turn.catch(() => {}).then(() => post(what, body)));

  function base64(bytes) {
    let text = "";
    for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    return btoa(text);
  }

  // Online (the Cloudflare server): files are handed to GitHub one at a time first, then saved by name.
  // This keeps each request small enough for the free plan.
  const upload = async (bytes) => (await send("blob", { encoding: "base64", content: base64(bytes) })).sha;
  const gzip = async (bytes) => new Uint8Array(await new Response(new Blob([bytes]).stream().pipeThrough(new CompressionStream("gzip"))).arrayBuffer());
  async function addOnline(items) {
    const sent = [];
    for (const i of items) sent.push({ meta: i.meta, sha: await upload(i.bytes) });
    return send("runs", { items: sent });
  }

  // A run file never changes once saved, so each is downloaded once a visit, however many tabs ask for it.
  const runFiles = new Map();
  function runFile(url) {
    if (!runFiles.has(url)) {
      const got = fetch(url, { cache: "no-store" }).then(async (res) => ({ status: res.status, bytes: await res.arrayBuffer() }));
      runFiles.set(url, got);
      got.then((r) => { if (r.status !== 200) runFiles.delete(url); }, () => runFiles.delete(url));
    }
    return runFiles.get(url).then((r) => new Response(r.bytes, { status: r.status }));
  }

  const real = {
    said: "", // what the server said about the last save
    async fetch(url, options) {
      const name = url.slice(DATA.length);
      if (name.startsWith("runs/")) return runFile(url);
      const res = await fetch(url, { cache: "no-store", ...options });
      if (name === "history.db") historyVersion = res.headers.get("X-Version") || "";
      if (name in lastRead && res.ok) lastRead[name] = await res.clone().json();
      return res;
    },
    index: async () => (await real.fetch(DATA + "runs_meta.json")).json(),
    addRuns: (items) => (window.REAL.online ? addOnline(items)
      : send("runs", { items: items.map((i) => ({ meta: i.meta, bytes: base64(i.bytes) })) })),
    deleteRuns: (ids) => send("delete", { ids }),
    updateMeta: (updates) => send("meta", { updates }),
    saveHistory: async (bytes) => send("history", window.REAL.online
      ? { sha: await upload(await gzip(bytes)), version: historyVersion }
      : { bytes: base64(bytes), version: historyVersion }),
    saveSettings: (after) => send("settings", { before: lastRead["user_settings.json"], after }),
    saveCalibration: (after) => send("calibration", { before: lastRead["calibration.json"], after }),
    saveLog: (log, before, after) => send("log", { log, before, after }),
    // can this save without stopping to ask? Used for what is saved just by looking at a page
    unlocked: () => sessionStorage.getItem(CODE) !== null,
  };
  if (window.REAL) {
    // the made-up entries and pointers kept while the page was being built
    for (const key of Object.keys(localStorage)) if (/^running-lab:.*\.json$/.test(key)) localStorage.removeItem(key);
    window.Store = real;
    return;
  }

  window.Store = {
    fetch: get, index, addRuns, deleteRuns, updateMeta,
    saveHistory: (bytes) => save("history.db", bytes), // one write: the old history stays if it fails
    saveSettings: (settings) => save("user_settings.json", settings),
    saveCalibration: (points) => save("calibration.json", points),
  };
})();
