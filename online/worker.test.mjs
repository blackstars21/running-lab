// node --test online/worker.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { PretendGitHub } from "./pretend.mjs";
import worker from "./worker.js";

const env = { GITHUB_TOKEN: "pretend-token", PASSCODE: "open sesame", GITHUB_REPO: "me/lab", GITHUB_BRANCH: "data" };
const run = (id, start, extra = {}) => ({ run_id: id, start_time_utc: start, duration_sec: 1800, file_hash: id, ...extra });
const start = () => {
  const hub = new PretendGitHub({
    "data/ian/runs_meta.json": JSON.stringify([run("a", "2026-12-01T10:00:00+00:00")]),
    "data/ian/runs/a.parquet": "AAA",
    "data/ian/user_settings.json": JSON.stringify({ hr_max: 190 }),
    "data/ian/pain_log.json": JSON.stringify([{ id: "1", pain: 2 }]),
    "seed/history.db.gz": "packed",
  });
  globalThis.fetch = (url, options) => hub.fetch(url, options);
  return hub;
};
const call = (path, init) => worker.fetch(new Request(`https://lab.example${path}`, init), env);
const save = (what, body, code = "open%20sesame") => call(`/api/save/${what}`, {
  method: "POST", headers: code === null ? {} : { "X-Passcode": code }, body: JSON.stringify(body) });
const read = (hub, name) => JSON.parse(hub.files.get(`data/ian/${name}`));

test("anyone can view; the token and passcode are never sent out", async () => {
  start();
  const mode = await (await call("/mode.js")).text();
  assert.match(mode, /"online":true/);
  assert.match(mode, /"pain":\[\{"id":"1"/);
  assert.doesNotMatch(mode, /pretend-token|open sesame/);
  assert.equal(await (await call("/sample/ian/runs/a.parquet")).text(), "AAA");
  const history = await call("/sample/ian/history.db");
  assert.equal(history.headers.get("Content-Encoding"), "gzip");
  assert.equal(history.headers.get("X-Version"), "");
});

test("only the page's own data files can be read", async () => {
  start();
  for (const name of ["../../seed/history.db.gz", "runs/..%2F..%2Fx.parquet", "pain_log.base.json", "trackpoints.parquet"]) {
    assert.equal((await call(`/sample/ian/${name}`)).status, 404, name);
  }
});

test("every save without the passcode is refused and changes nothing", async () => {
  const hub = start();
  const bodies = { log: { log: "pain", before: [], after: [] }, runs: { items: [] }, delete: { ids: ["a"] },
    meta: { updates: {} }, settings: { before: {}, after: {} }, calibration: { before: [], after: [] },
    history: { sha: "1".repeat(40) }, blob: { content: "eA==", encoding: "base64" } };
  for (const [what, body] of Object.entries(bodies)) {
    for (const code of [null, "", "open", "open%20sesame%20"]) assert.equal((await save(what, body, code)).status, 401, what);
  }
  assert.equal((await worker.fetch(new Request("https://lab.example/api/save/delete", { method: "POST",
    headers: { "X-Passcode": "" }, body: "{}" }), { ...env, PASSCODE: undefined })).status, 401);
  assert.equal((await call("/sample/ian/runs/a.parquet", { method: "DELETE" })).status, 405);
  assert.deepEqual(hub.writes, []);
});

test("a run is added once, edited, then deleted", async () => {
  const hub = start();
  const sha = (await (await save("blob", { content: Buffer.from("BBB").toString("base64"), encoding: "base64" })).json()).sha;
  const items = [{ meta: run("b", "2026-12-05T10:00:00+00:00"), sha }];
  assert.equal((await (await save("runs", { items })).json()).message, "Synced to GitHub");
  assert.equal(hub.files.get("data/ian/runs/b.parquet").toString(), "BBB");
  assert.equal((await (await save("runs", { items })).json()).message, "Nothing new to add");
  await save("meta", { updates: { b: { treadmill_kmh: 10 } } });
  assert.equal(read(hub, "runs_meta.json")[1].treadmill_kmh, 10);
  await save("delete", { ids: ["b", "not-there"] });
  assert.ok(!hub.files.has("data/ian/runs/b.parquet"));
  assert.deepEqual(read(hub, "runs_meta.json").map((m) => m.run_id), ["a"]);
});

test("a save that lands at the same moment as another keeps both", async () => {
  const hub = start();
  hub.beforeMove = () => {
    hub.beforeMove = null;
    hub.put("data/ian/pain_log.json", JSON.stringify([{ id: "1", pain: 2 }, { id: "other", pain: 5 }]));
  };
  const out = await (await save("log", { log: "pain", before: [{ id: "1", pain: 2 }], after: [{ id: "1", pain: 2 }, { id: "mine", pain: 1 }] })).json();
  assert.deepEqual(out.entries.map((e) => e.id), ["1", "other", "mine"]);
  assert.deepEqual(read(hub, "pain_log.json"), out.entries);
});

test("settings, calibration and history", async () => {
  const hub = start();
  await save("settings", { before: { hr_max: 190, hr_rest: 52 }, after: { hr_max: 190, hr_rest: 50, junk: 1 } });
  const settings = read(hub, "user_settings.json");
  assert.deepEqual([settings.hr_max, settings.hr_rest, settings.junk], [190, 50, undefined]);
  await save("calibration", { before: [], after: [{ speed: 10, hr: 150 }] });
  assert.equal(read(hub, "calibration.json").length, 1);
  const sha = (await (await save("blob", { content: "eA==", encoding: "base64" })).json()).sha;
  assert.equal((await save("history", { sha, version: "" })).status, 200);
  assert.equal((await save("history", { sha, version: "" })).status, 409); // it changed since that page read it
});

test("a damaged file is not overwritten", async () => {
  const hub = start();
  hub.put("data/ian/pain_log.json", "{oops");
  assert.equal((await save("log", { log: "pain", before: [], after: [{ id: "2" }] })).status, 500);
  assert.equal(hub.files.get("data/ian/pain_log.json").toString(), "{oops");
});

// The page's own saving code (web/store.js) talking to this server.
test("the page saves a run, waits when told to slow down, and downloads each run file once", async () => {
  const hub = start();
  const asked = [];
  let busy = true;
  const kept = new Map([["running-lab:passcode", "open sesame"]]);
  globalThis.window = { REAL: { online: true } };
  globalThis.localStorage = {};
  globalThis.sessionStorage = { getItem: (k) => kept.get(k) ?? null, setItem: (k, v) => kept.set(k, v), removeItem: (k) => kept.delete(k) };
  globalThis.fetch = async (url, options) => {
    if (url.startsWith("https://api.github.com")) return hub.fetch(url, options);
    asked.push(url);
    if (busy && url === "api/save/blob") { busy = false; return new Response("{}", { status: 429 }); }
    return call(`/${url}`, options);
  };
  const wait = globalThis.setTimeout;
  globalThis.setTimeout = (done) => wait(done, 0);
  try {
    new Function(readFileSync(new URL("../web/store.js", import.meta.url), "utf8"))();
    await window.Store.addRuns([{ meta: run("b", "2026-12-02T10:00:00+00:00"), bytes: new TextEncoder().encode("BBB") }]);
    assert.equal(hub.files.get("data/ian/runs/b.parquet").toString(), "BBB");
    assert.equal(asked.filter((u) => u === "api/save/blob").length, 2);
    for (const method of ["HEAD", "GET"]) {
      assert.equal(await (await window.Store.fetch("sample/ian/runs/a.parquet", { method })).text(), "AAA");
    }
    assert.equal(asked.filter((u) => u.endsWith("a.parquet")).length, 1);
  } finally {
    globalThis.setTimeout = wait;
  }
});
