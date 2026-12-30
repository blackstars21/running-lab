// A pretend GitHub in memory, for the tests and for trying the online server on this computer:
//   node online/pretend.mjs      serves the built page on made-up data at http://127.0.0.1:8766 (passcode: open sesame)
// Nothing goes online.
import { createHash } from "node:crypto";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { createServer } from "node:http";
import { fileURLToPath, pathToFileURL } from "node:url";
import { gzipSync } from "node:zlib";
import worker from "./worker.js";

const sha = (data) => createHash("sha1").update(data).digest("hex");
const reply = (status, body) => new Response(body === undefined ? null : JSON.stringify(body), { status });

export class PretendGitHub {
  constructor(files = {}) {
    this.files = new Map(Object.entries(files).map(([k, v]) => [k, Buffer.from(v)]));
    this.blobs = new Map();
    this.trees = new Map();
    this.commits = new Map();
    this.head = "0".repeat(40);
    this.writes = [];
    this.beforeMove = null; // a test puts another device's save here
  }

  put(path, data) {
    this.files.set(path, Buffer.from(data));
    this.head = sha(this.head + path + data);
  }

  async fetch(url, { method = "GET", body, headers = {} } = {}) {
    const path = new URL(url).pathname.replace(/^\/repos\/[^/]+\/[^/]+/, "");
    if (method !== "GET") this.writes.push(`${method} ${path}`);
    const sent = body ? await new Response(body).json() : null;
    if (path.startsWith("/contents/")) {
      const name = path.slice(10);
      if (this.files.has(name)) return new Response(this.files.get(name));
      const inside = [...this.files].filter(([p]) => p.slice(0, p.lastIndexOf("/")) === name)
        .map(([p, d]) => ({ name: p.split("/").pop(), type: "file", sha: sha(d) }));
      return inside.length ? reply(200, inside) : reply(404);
    }
    if (path === "/git/ref/heads/data") return reply(200, { object: { sha: this.head } });
    if (path.startsWith("/git/commits/")) return reply(200, { tree: { sha: "tree" } });
    if (path === "/git/blobs") {
      const data = Buffer.from(sent.content, "base64");
      this.blobs.set(sha(data), data);
      return reply(201, { sha: sha(data) });
    }
    if (path === "/git/trees") {
      const id = sha(JSON.stringify(sent.tree));
      this.trees.set(id, sent.tree);
      return reply(201, { sha: id });
    }
    if (path === "/git/commits") {
      const id = sha(sent.parents[0] + sent.tree);
      this.commits.set(id, sent);
      return reply(201, { sha: id });
    }
    if (path === "/git/refs/heads/data") {
      this.beforeMove?.();
      const made = this.commits.get(sent.sha);
      if (made.parents[0] !== this.head) return reply(422, { message: "not a fast forward" });
      for (const e of this.trees.get(made.tree)) {
        if (e.sha === null) this.files.delete(e.path);
        else this.files.set(e.path, e.content !== undefined ? Buffer.from(e.content) : this.blobs.get(e.sha));
      }
      this.head = sent.sha;
      return reply(200, {});
    }
    return reply(404);
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const sample = fileURLToPath(new URL("../web/sample/ian/", import.meta.url));
  const files = {};
  for (const name of readdirSync(sample, { recursive: true })) {
    const path = name.replaceAll("\\", "/");
    if (/\.(json|parquet)$/.test(path)) files[`data/ian/${path}`] = readFileSync(sample + path);
  }
  if (existsSync(sample + "history.db")) files["seed/history.db.gz"] = gzipSync(readFileSync(sample + "history.db"));
  const hub = new PretendGitHub(files);
  globalThis.fetch = (url, options) => hub.fetch(url, options);
  const env = { GITHUB_TOKEN: "pretend", PASSCODE: "open sesame", GITHUB_REPO: "me/lab", GITHUB_BRANCH: "data" };
  const pages = fileURLToPath(new URL("public", import.meta.url));
  const types = { html: "text/html", css: "text/css", js: "text/javascript" };
  createServer(async (req, res) => {
    const chunks = [];
    for await (const c of req) chunks.push(c);
    const path = new URL(req.url, "http://127.0.0.1").pathname;
    const page = pages + (path === "/" ? "/index.html" : path);
    if (/^\/[\w.]*$/.test(path) && existsSync(page)) {
      res.writeHead(200, { "Content-Type": types[page.split(".").pop()] });
      return res.end(readFileSync(page));
    }
    const answer = await worker.fetch(new Request(`http://127.0.0.1${req.url}`, {
      method: req.method, headers: req.headers, body: chunks.length ? Buffer.concat(chunks) : undefined }), env);
    res.writeHead(answer.status, Object.fromEntries(answer.headers));
    res.end(Buffer.from(await answer.arrayBuffer()));
  }).listen(8766, "127.0.0.1", () => console.log("http://127.0.0.1:8766  passcode: open sesame"));
}
