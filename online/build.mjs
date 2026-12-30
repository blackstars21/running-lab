// Copies the page files, and nothing else, from web/ into public/. mode.js is left out: the server writes it.
import { copyFileSync, mkdirSync, readdirSync, rmSync } from "node:fs";

const from = new URL("../web/", import.meta.url), to = new URL("public/", import.meta.url);
rmSync(to, { recursive: true, force: true });
mkdirSync(to);
for (const f of readdirSync(from, { withFileTypes: true })) {
  if (f.isFile() && /\.(html|css|js)$/.test(f.name) && f.name !== "mode.js") copyFileSync(new URL(f.name, from), new URL(f.name, to));
}
