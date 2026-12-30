// Reads and writes the app's history database (a SQLite file) in the browser. Only what the app writes: plain
// tables, UTF-8 text, no indexes, no WAL. Sqlite.open(buffer).table(name) -> one object per row, or null if absent.
// Sqlite.build(tables) makes a whole new file; nothing is ever changed in place.
"use strict";
(function () {
  function open(buffer) {
    const bytes = new Uint8Array(buffer.buffer || buffer, buffer.byteOffset || 0, buffer.byteLength);
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const text = new TextDecoder();
    if (bytes.length < 100 || text.decode(bytes.subarray(0, 15)) !== "SQLite format 3") throw new Error("not a database file");
    if (bytes[18] !== 1 || view.getUint32(56) > 1) throw new Error("this kind of database cannot be read here");
    const pageSize = view.getUint16(16) === 1 ? 65536 : view.getUint16(16);
    const usable = pageSize - bytes[20];

    function varint(at) {
      let v = 0;
      for (let i = 0; i < 8; i++) {
        const b = bytes[at + i];
        v = v * 128 + (b & 0x7f);
        if (b < 128) return [v, at + i + 1];
      }
      return [v * 256 + bytes[at + 8], at + 9];
    }

    // A record too big for its page carries on in a chain of overflow pages.
    function payload(at, size) {
      const most = usable - 35;
      if (size <= most) return bytes.subarray(at, at + size);
      const least = Math.floor(((usable - 12) * 32) / 255) - 23;
      let here = least + ((size - least) % (usable - 4));
      if (here > most) here = least;
      const out = new Uint8Array(size);
      out.set(bytes.subarray(at, at + here));
      let done = here, next = view.getUint32(at + here);
      while (done < size && next) {
        const page = (next - 1) * pageSize, n = Math.min(size - done, usable - 4);
        out.set(bytes.subarray(page + 4, page + 4 + n), done);
        done += n;
        next = view.getUint32(page);
      }
      return out;
    }

    function record(data) {
      const v = new DataView(data.buffer, data.byteOffset, data.byteLength);
      let [headerSize, at] = varintIn(data, 0);
      let body = headerSize;
      const row = [];
      while (at < headerSize) {
        let type;
        [type, at] = varintIn(data, at);
        let value = null, size = 0;
        if (type >= 1 && type <= 6) {
          size = [1, 2, 3, 4, 6, 8][type - 1];
          value = data[body] > 127 ? -1 : 0; // sign
          for (let i = 0; i < size; i++) value = value * 256 + data[body + i];
        } else if (type === 7) { size = 8; value = v.getFloat64(body); }
        else if (type === 8 || type === 9) value = type - 8;
        else if (type >= 12) {
          size = Math.floor((type - 12) / 2);
          value = type % 2 ? text.decode(data.subarray(body, body + size)) : data.slice(body, body + size);
        }
        body += size;
        row.push(value);
      }
      return row;
    }
    function varintIn(data, at) {
      let v = 0;
      for (let i = 0; i < 8; i++) {
        v = v * 128 + (data[at + i] & 0x7f);
        if (data[at + i] < 128) return [v, at + i + 1];
      }
      return [v * 256 + data[at + 8], at + 9];
    }

    function walk(number, each) {
      const start = (number - 1) * pageSize, head = number === 1 ? start + 100 : start;
      const kind = bytes[head], cells = view.getUint16(head + 3);
      if (kind !== 5 && kind !== 13) throw new Error("the database is damaged");
      const pointers = head + (kind === 5 ? 12 : 8);
      for (let i = 0; i < cells; i++) {
        let at = start + view.getUint16(pointers + 2 * i);
        if (kind === 5) { walk(view.getUint32(at), each); continue; }
        let size;
        [size, at] = varint(at);
        [, at] = varint(at); // row number
        each(payload(at, size));
      }
      if (kind === 5) walk(view.getUint32(head + 8), each);
    }

    const schema = new Map();
    let extras = false; // indexes, views, triggers
    walk(1, (values) => {
      const [type, name, , root, sql] = record(values);
      if (type === "table") schema.set(name, { root, sql });
      else extras = true;
    });

    // Column names and declared types, from the CREATE TABLE line.
    function columns(sql) {
      const inside = sql.slice(sql.indexOf("(") + 1, sql.lastIndexOf(")"));
      return [...inside.matchAll(/\s*(?:"((?:[^"]|"")*)"|([^\s,"]+))([^,]*)(?:,|$)/g)]
        .map((m) => ({ name: m[1] !== undefined ? m[1].replaceAll('""', '"') : m[2], type: m[3].trim().toUpperCase() }));
    }

    return {
      columns: (name) => (schema.has(name) ? columns(schema.get(name).sql) : null),
      // keep(row) picks rows as they are read, so one run's readings don't mean holding them all
      table(name, keep) {
        const found = schema.get(name);
        if (!found) return null;
        const names = columns(found.sql).map((c) => c.name), rows = [];
        walk(found.root, (data) => {
          const values = record(data), row = {};
          names.forEach((n, i) => { row[n] = i < values.length ? values[i] : null; });
          if (!keep || keep(row)) rows.push(row);
        });
        return rows;
      },
      // For writing the file again: every table with its rows still packed, so untouched rows stay exactly as they were.
      dump() {
        if (extras) throw new Error("this database has parts that cannot be written here");
        return [...schema].map(([name, { root, sql }]) => {
          const records = [];
          walk(root, (data) => records.push(data));
          return { name, sql, records };
        });
      },
    };
  }

  // ---------- writing ----------
  const PAGE = 4096;
  const utf8 = new TextEncoder();

  function putVarint(n, out) {
    const low = [n % 128];
    for (n = Math.floor(n / 128); n > 0; n = Math.floor(n / 128)) low.push((n % 128) | 128);
    for (let i = low.length - 1; i >= 0; i--) out.push(low[i]); // never more than 8 bytes for what is written here
    return out;
  }

  const createSql = (name, columns) => `CREATE TABLE "${name}" (\n${columns.map((c) => `"${c.name.replaceAll('"', '""')}" ${c.type}`).join(",\n  ")}\n)`;

  // One row. A REAL column always holds decimals; a TEXT column always holds text.
  function encodeRow(values, types) {
    const head = [], parts = [];
    let size = 0;
    values.forEach((v, i) => {
      if (v === null || v === undefined || Number.isNaN(v)) { head.push(0); return; }
      if (typeof v === "boolean") v = Number(v);
      if (types[i] === "TEXT" && typeof v === "number") v = String(v);
      let bytes;
      if (typeof v === "string") { bytes = utf8.encode(v); putVarint(13 + 2 * bytes.length, head); }
      else if (v instanceof Uint8Array) { bytes = v; putVarint(12 + 2 * bytes.length, head); }
      else if (types[i] !== "REAL" && Number.isSafeInteger(v)) {
        if (v === 0 || v === 1) { head.push(8 + v); return; }
        const at = [1, 2, 3, 4, 6, 8].findIndex((n) => v >= -(2 ** (8 * n - 1)) && v < 2 ** (8 * n - 1));
        bytes = new Uint8Array([1, 2, 3, 4, 6, 8][at]);
        for (let j = bytes.length - 1, rest = BigInt(v); j >= 0; j--, rest >>= 8n) bytes[j] = Number(rest & 255n);
        head.push(at + 1);
      } else {
        bytes = new Uint8Array(8);
        new DataView(bytes.buffer).setFloat64(0, v);
        head.push(7);
      }
      parts.push(bytes);
      size += bytes.length;
    });
    let length = head.length + 1; // the header's length counts itself
    while (putVarint(length, []).length + head.length !== length) length++;
    const start = putVarint(length, []);
    const out = new Uint8Array(length + size);
    out.set(start);
    out.set(head, start.length);
    let at = length;
    for (const p of parts) { out.set(p, at); at += p.length; }
    return out;
  }

  // tables: [{name, sql, records}] -> the bytes of a database file.
  function build(tables) {
    const pages = [null]; // page 1 lists the tables; it is filled in last
    const add = () => pages.push(new Uint8Array(PAGE)) && pages.length;

    // A row as it sits on a leaf page. One too big for its page carries on in a chain of overflow pages.
    function leafCell(data, row) {
      const size = data.length, most = PAGE - 35;
      let here = size;
      if (size > most) {
        const least = Math.floor(((PAGE - 12) * 32) / 255) - 23;
        here = least + ((size - least) % (PAGE - 4));
        if (here > most) here = least;
      }
      const head = putVarint(row, putVarint(size, []));
      const cell = new Uint8Array(head.length + here + (here < size ? 4 : 0));
      cell.set(head);
      cell.set(data.subarray(0, here), head.length);
      if (here < size) {
        let number = add();
        new DataView(cell.buffer).setUint32(head.length + here, number);
        for (let done = here; done < size; done += PAGE - 4) {
          const page = pages[number - 1];
          page.set(data.subarray(done, done + PAGE - 4), 4);
          if (done + PAGE - 4 < size) { number = add(); new DataView(page.buffer).setUint32(0, number); }
        }
      }
      return cell;
    }

    function fill(page, offset, kind, cells, right) {
      const view = new DataView(page.buffer);
      let end = PAGE, pointer = offset + (kind === 5 ? 12 : 8);
      page[offset] = kind;
      view.setUint16(offset + 3, cells.length);
      for (const cell of cells) {
        end -= cell.length;
        page.set(cell, end);
        view.setUint16(pointer, end);
        pointer += 2;
      }
      view.setUint16(offset + 5, end);
      if (kind === 5) view.setUint32(offset + 8, right);
    }

    // Writes one table's tree and returns its top page.
    function tree(records) {
      let level = [], cells = [], used = 8;
      const leaf = (last) => {
        const number = add();
        fill(pages[number - 1], 0, 13, cells);
        level.push({ number, last });
        cells = []; used = 8;
      };
      records.forEach((data, i) => {
        const cell = leafCell(data, i + 1);
        if (used + cell.length + 2 > PAGE) leaf(i);
        cells.push(cell);
        used += cell.length + 2;
      });
      leaf(records.length);
      const FAN = 300; // pointers to pages per page above; each takes at most 14 bytes
      while (level.length > 1) {
        const above = [];
        for (let i = 0; i < level.length;) {
          let n = Math.min(FAN, level.length - i);
          if (level.length - i - n === 1) n--; // never leave one page on its own
          const group = level.slice(i, i + n), right = group.pop();
          const number = add();
          fill(pages[number - 1], 0, 5, group.map((child) => {
            return Uint8Array.from(putVarint(child.last, [child.number >>> 24, (child.number >>> 16) & 255, (child.number >>> 8) & 255, child.number & 255]));
          }), right.number);
          above.push({ number, last: right.last });
          i += n;
        }
        level = above;
      }
      return level[0].number;
    }

    const listing = tables.map((t, i) => leafCell(encodeRow(["table", t.name, t.name, tree(t.records), t.sql], ["TEXT", "TEXT", "TEXT", "INTEGER", "TEXT"]), i + 1));
    if (listing.reduce((a, c) => a + c.length + 2, 108) > PAGE) throw new Error("too many tables for this database");
    const first = (pages[0] = new Uint8Array(PAGE));
    fill(first, 100, 13, listing);
    first.set(utf8.encode("SQLite format 3\0"));
    const view = new DataView(first.buffer);
    view.setUint16(16, PAGE);
    first.set([1, 1, 0, 64, 32, 32], 18);
    for (const [at, v] of [[24, 1], [28, pages.length], [40, 1], [44, 4], [56, 1], [92, 1], [96, 3045000]]) view.setUint32(at, v);

    const out = new Uint8Array(pages.length * PAGE);
    pages.forEach((page, i) => out.set(page, i * PAGE));
    return out;
  }

  const api = { open, build, encodeRow, createSql };
  if (typeof module !== "undefined") module.exports = api;
  else window.Sqlite = api;
})();
