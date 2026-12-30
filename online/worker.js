// The online server: web/real.py and app.py's saving rules, for Cloudflare. It reads and saves the same
// GitHub `data` branch as the current app. The token and passcode are Cloudflare secrets, never written here.
// Anyone can view; every save needs the passcode. Run files and the history arrive already packed by the page
// and are passed straight to GitHub, which keeps each request within the free plan's processor time.

const DIR = "data/ian";
const PREFIX = "/sample/ian/"; // where the page asks for data
const HISTORY = "history/my-data.db.gz";
const SEED = "seed/history.db.gz";
export const LOGS = { morning: "morning_log.json", pain: "pain_log.json", rehab: "rehab_log.json",
  experiments: "experiments.json", pointers: "pointer_log.json" };
const FILES = ["runs_meta.json", "user_settings.json", "calibration.json"];
// app.py's default_settings()
export const DEFAULTS = { hr_max: 196, hr_rest: 52, cutoff_pace_sec: 390, fastest_pace_sec: 150, hr_lag_sec: 25,
  bin_sec: 15, half_life_days: 21, model_order: 1, filter_dropouts: true, weight_settled: true,
  exclude_hills: true, min_cadence_spm: 130, manual_heat_offset_bpm: 10.0 };
const MAX_SAVE = 2 * 1024 * 1024; // run files and history go through /api/blob, which is not read here

class Refused extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

// ---------- GitHub ----------
function github(env, path, { method = "GET", body, accept = "application/vnd.github+json" } = {}) {
  return fetch(`https://api.github.com/repos/${env.GITHUB_REPO}${path}`, { method, body,
    headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: accept, "User-Agent": "running-lab",
      "X-GitHub-Api-Version": "2022-11-28", ...(body ? { "Content-Type": "application/json" } : {}) } });
}
async function ask(env, path, options) {
  const res = await github(env, path, options);
  if (!res.ok) throw new Refused(502, `GitHub error (${res.status}).`);
  return res.json();
}
// The file's reply, or null if there is no such file. Anything else is an error: never "empty".
async function raw(env, path, ref) {
  const res = await github(env, `/contents/${path}?ref=${encodeURIComponent(ref)}`, { accept: "application/vnd.github.raw+json" });
  if (res.status === 404) return null;
  if (!res.ok) throw new Refused(502, `GitHub error (${res.status}).`);
  return res;
}
async function json(env, path, ref, fallback) {
  const res = await raw(env, path, ref);
  if (!res) return fallback;
  try {
    return await res.json();
  } catch {
    throw new Refused(500, `${path.split("/").pop()} on GitHub is damaged, so nothing was changed.`);
  }
}
async function list(env, path, ref) {
  const res = await github(env, `/contents/${path}?ref=${encodeURIComponent(ref)}`);
  if (res.status === 404) return [];
  if (!res.ok) throw new Refused(502, `GitHub error (${res.status}).`);
  return res.json();
}
const historyVersion = async (env, ref) => (await list(env, "history", ref)).find((f) => f.name === "my-data.db.gz")?.sha || "";

// One commit on the data branch. `changes(head)` reads what is there at `head` and returns the tree entries;
// if another save lands first, it is run again on the newer files, so neither save is lost.
async function commit(env, message, changes) {
  for (let attempt = 0; attempt < 3; attempt++) {
    const head = (await ask(env, `/git/ref/heads/${env.GITHUB_BRANCH}`)).object.sha;
    const entries = await changes(head);
    if (!entries.length) return false;
    const base = (await ask(env, `/git/commits/${head}`)).tree.sha;
    const tree = await ask(env, "/git/trees", { method: "POST",
      body: JSON.stringify({ base_tree: base, tree: entries.map((e) => ({ mode: "100644", type: "blob", ...e })) }) });
    const made = await ask(env, "/git/commits", { method: "POST", body: JSON.stringify({ message, tree: tree.sha, parents: [head] }) });
    const moved = await github(env, `/git/refs/heads/${env.GITHUB_BRANCH}`, { method: "PATCH", body: JSON.stringify({ sha: made.sha, force: false }) });
    if (moved.ok) return true;
    if (moved.status !== 422) throw new Refused(502, `GitHub error (${moved.status}). Nothing was changed.`);
  }
  throw new Refused(503, "GitHub is busy, so nothing was changed. Try again.");
}
const file = (path, value) => ({ path, content: JSON.stringify(value, null, 2) });

// ---------- app.py's and log_common.py's rules ----------
const same = (a, b) => {
  if (a === b) return true;
  if (!a || !b || typeof a !== "object" || typeof b !== "object" || Array.isArray(a) !== Array.isArray(b)) return false;
  const keys = Object.keys(a);
  return keys.length === Object.keys(b).length && keys.every((k) => k in b && same(a[k], b[k]));
};
export function merge(base, local, remote) {
  const keyed = (entries) => new Map(entries.map((e) => [e.id || e.date, e]));
  const [was, here, there] = [base, local, remote].map(keyed);
  return [...new Set([...there.keys(), ...here.keys()])]
    .map((k) => (same(here.get(k) ?? null, was.get(k) ?? null) ? there.get(k) : here.get(k)))
    .filter((e) => e != null);
}
export function findDuplicate(meta, existing) {
  const t0 = Date.parse(meta.start_time_utc);
  return existing.find((m) => {
    if ((m.file_hash ?? null) === meta.file_hash) return true;
    const dt = Math.abs(Date.parse(m.start_time_utc) - t0) / 1000;
    return dt <= 90 && Math.abs(m.duration_sec - meta.duration_sec) / Math.max(meta.duration_sec, 1) < 0.15;
  });
}
const byStart = (a, b) => ((a.start_time_utc || "") < (b.start_time_utc || "") ? -1 : (a.start_time_utc || "") > (b.start_time_utc || "") ? 1 : 0);
const runIndex = async (env, ref) => (await json(env, `${DIR}/runs_meta.json`, ref, [])).filter((m) => m.run_id);
const runPath = (id) => `${DIR}/runs/${id}.parquet`;
const goodId = (id) => typeof id === "string" && /^[A-Za-z0-9_-]+$/.test(id);
const goodSha = (sha) => typeof sha === "string" && /^[0-9a-f]{40}$/.test(sha);
const synced = { message: "Synced to GitHub" };

const SAVES = {
  async log(env, body) {
    const name = LOGS[body.log];
    if (!name || !Array.isArray(body.before) || !Array.isArray(body.after)) throw new Refused(400, "Unknown log.");
    const path = `${DIR}/${name}`;
    let entries;
    await commit(env, `Update ${name}`, async (head) => {
      const now = await json(env, path, head, []);
      entries = merge(body.before, body.after, now);
      return same(entries, now) ? [] : [file(path, entries)];
    });
    return { message: "Synced to GitHub.", entries };
  },

  async runs(env, body) {
    let added = 0;
    await commit(env, "Add run(s) for Ian", async (head) => {
      let meta = await runIndex(env, head);
      const there = new Set((await list(env, `${DIR}/runs`, head)).map((f) => f.name));
      const entries = [];
      for (const { meta: m, sha } of body.items) {
        if (!goodId(m?.run_id) || !goodSha(sha)) throw new Refused(400, "Bad run.");
        if (!there.has(`${m.run_id}.parquet`)) meta = meta.filter((e) => e.run_id !== m.run_id);
        if (findDuplicate(m, meta)) continue;
        meta.push(m);
        entries.push({ path: runPath(m.run_id), sha });
      }
      added = entries.length;
      return added ? [...entries, file(`${DIR}/runs_meta.json`, meta.sort(byStart))] : [];
    });
    return added ? synced : { message: "Nothing new to add" };
  },

  async delete(env, body) {
    await commit(env, "Delete run(s) for Ian", async (head) => {
      const meta = await runIndex(env, head);
      const ids = new Set(body.ids.filter((id) => goodId(id) && meta.some((m) => m.run_id === id)));
      if (!ids.size) return [];
      const there = new Set((await list(env, `${DIR}/runs`, head)).map((f) => f.name));
      return [...[...ids].filter((id) => there.has(`${id}.parquet`)).map((id) => ({ path: runPath(id), sha: null })),
        file(`${DIR}/runs_meta.json`, meta.filter((m) => !ids.has(m.run_id)))];
    });
    return synced;
  },

  async meta(env, body) {
    await commit(env, "Run details", async (head) => {
      const meta = await runIndex(env, head);
      let touched = false;
      for (const m of meta) {
        if (Object.hasOwn(body.updates, m.run_id)) { Object.assign(m, body.updates[m.run_id]); touched = true; }
      }
      return touched ? [file(`${DIR}/runs_meta.json`, meta)] : [];
    });
    return synced;
  },

  async settings(env, body) {
    await commit(env, "Settings (Ian)", async (head) => {
      const saved = await json(env, `${DIR}/user_settings.json`, head, {});
      const now = { ...DEFAULTS };
      for (const [k, v] of Object.entries(saved)) if (k in now) now[k] = v;
      for (const [k, v] of Object.entries(body.after)) if (k in now && !same(body.before[k] ?? null, v)) now[k] = v;
      return [file(`${DIR}/user_settings.json`, now)];
    });
    return synced;
  },

  async calibration(env, body) {
    const { before, after } = body;
    const has = (points, p) => points.some((q) => same(p, q));
    await commit(env, "Calibration (Ian)", async (head) => {
      const now = await json(env, `${DIR}/calibration.json`, head, []);
      const points = now.filter((p) => has(after, p) || !has(before, p)); // drop what was removed on this page
      for (const p of after) if (!has(before, p) && !has(points, p)) points.push(p);
      return [file(`${DIR}/calibration.json`, points)];
    });
    return synced;
  },

  async history(env, body) {
    if (!goodSha(body.sha)) throw new Refused(400, "That is not a history database.");
    await commit(env, "History update", async (head) => {
      if ((body.version || "") !== (await historyVersion(env, head))) {
        throw new Refused(409, "The history changed in the other app. Reload this page, then import again.");
      }
      return [{ path: HISTORY, sha: body.sha }];
    });
    return { message: "History copied to GitHub." };
  },
};

// ---------- requests ----------
function answer(body, status = 200, type = "application/json", extra = {}) {
  return new Response(body, { status, headers: { "Content-Type": type, "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff", ...extra } });
}
const reply = (value, status) => answer(JSON.stringify(value), status);

async function checkPasscode(env, given) {
  let text = "";
  try { text = decodeURIComponent(given || ""); } catch {}
  const hash = async (s) => new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s)));
  const [a, b] = await Promise.all([hash(text), hash(env.PASSCODE || "")]);
  let differ = 0;
  for (let i = 0; i < a.length; i++) differ |= a[i] ^ b[i];
  if (!env.PASSCODE || differ) {
    await new Promise((done) => setTimeout(done, 1000)); // slows guessing
    throw new Refused(401, "Wrong or missing passcode. Nothing was changed.");
  }
}

async function save(request, env, what) {
  // a limit on every try, right or wrong, so the passcode can't be guessed quickly
  const who = request.headers.get("CF-Connecting-IP") || "local";
  if (env.LIMITER && !(await env.LIMITER.limit({ key: who })).success) throw new Refused(429, "Too many saves at once. Wait a minute.");
  await checkPasscode(env, request.headers.get("X-Passcode"));
  if (!env.GITHUB_TOKEN) throw new Refused(503, "The token isn't set up yet, so nothing was changed.");
  if (what === "blob") {
    const res = await github(env, "/git/blobs", { method: "POST", body: request.body });
    if (!res.ok) throw new Refused(502, `GitHub upload error (${res.status}).`);
    return { sha: (await res.json()).sha };
  }
  if (!Object.hasOwn(SAVES, what)) throw new Refused(404, "Unknown save.");
  if (Number(request.headers.get("Content-Length") || 0) > MAX_SAVE) throw new Refused(413, "Too big to save.");
  let body;
  try { body = await request.json(); } catch { throw new Refused(400, "That save could not be read."); }
  return SAVES[what](env, body);
}

// What the page needs before it draws: the logs, and a warning if GitHub couldn't be read.
async function state(env) {
  const logs = {};
  let warning = env.GITHUB_TOKEN ? "" : "Not set up yet: the GitHub token is missing.";
  await Promise.all(Object.entries(LOGS).map(async ([key, name]) => {
    try {
      if (!env.GITHUB_TOKEN) throw new Error();
      logs[key] = await json(env, `${DIR}/${name}`, env.GITHUB_BRANCH, []);
    } catch {
      logs[key] = null; // the page says it can't be read, and saves nothing over it
      warning ||= "GitHub couldn't be read. Check the token, then reload.";
    }
  }));
  return { logs, warning, online: true };
}

async function data(env, name) {
  const branch = env.GITHUB_BRANCH;
  const missing = () => answer("", 404, "text/plain");
  if (name === "history.db") {
    const version = await historyVersion(env, branch);
    const res = await raw(env, version ? HISTORY : SEED, branch);
    if (!res) return missing();
    // sent still packed; the browser unpacks it
    return new Response(res.body, { encodeBody: "manual", headers: { "Content-Type": "application/octet-stream",
      "Content-Encoding": "gzip", "Cache-Control": "no-store", "X-Version": version } });
  }
  const run = /^runs\/([A-Za-z0-9_-]+)\.parquet$/.exec(name);
  if (!FILES.includes(name) && !run) return missing();
  const res = await raw(env, `${DIR}/${name}`, branch);
  return res ? answer(res.body, 200, "application/octet-stream") : missing();
}

export default {
  async fetch(request, env) {
    try {
      const { pathname } = new URL(request.url);
      if (request.method === "POST" && pathname.startsWith("/api/save/")) return reply(await save(request, env, pathname.slice(10)));
      if (request.method !== "GET" && request.method !== "HEAD") return reply({ message: "Not allowed." }, 405);
      if (pathname === "/mode.js") {
        const text = JSON.stringify(await state(env)).replaceAll("<", "\\u003c");
        return answer(`window.REAL = ${text};\n`, 200, "text/javascript");
      }
      if (pathname.startsWith(PREFIX)) return await data(env, decodeURIComponent(pathname.slice(PREFIX.length)));
      return answer("Not found", 404, "text/plain");
    } catch (e) {
      return reply({ message: e instanceof Refused ? e.message : "Something went wrong. Nothing was changed." }, e.status || 500);
    }
  },
};
