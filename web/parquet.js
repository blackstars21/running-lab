// Reads the run files the app saves (.parquet). Written for what pandas writes: flat tables,
// plain or dictionary values, no compression or Snappy. Anything else is refused with a message.
"use strict";
(function () {
  // Parquet describes itself in Thrift's "compact" form. This turns it into {fieldNumber: value}.
  function thrift(buf, pos) {
    const varint = () => {
      let out = 0, scale = 1, b;
      do { b = buf[pos++]; out += (b & 127) * scale; scale *= 128; } while (b & 128);
      return out;
    };
    const zigzag = () => { const n = varint(); return n % 2 ? -(n + 1) / 2 : n / 2; };
    const value = (type) => {
      if (type === 1 || type === 2) return type === 1;
      if (type === 3) return buf[pos++];
      if (type >= 4 && type <= 6) return zigzag();
      if (type === 7) { pos += 8; return null; }
      if (type === 8) { const n = varint(); pos += n; return buf.subarray(pos - n, pos); }
      if (type === 9 || type === 10) {
        const head = buf[pos++], n = head >> 4 === 15 ? varint() : head >> 4, kind = head & 15;
        return Array.from({ length: n }, () => (kind <= 2 ? buf[pos++] === 1 : value(kind)));
      }
      if (type === 12) return struct();
      throw new Error("unreadable run file (field type " + type + ")");
    };
    const struct = () => {
      const out = {};
      let id = 0;
      for (;;) {
        const head = buf[pos++];
        if (!head) return out;
        id = head >> 4 ? id + (head >> 4) : zigzag();
        out[id] = value(head & 15);
      }
    };
    const result = struct();
    return { value: result, end: pos };
  }

  function unsnappy(src, size) {
    const out = new Uint8Array(size);
    let i = 0, o = 0;
    while (src[i++] & 128); // the length, which we already know
    while (i < src.length) {
      const tag = src[i++], kind = tag & 3;
      let len, offset = 0;
      if (kind === 0) {
        len = tag >> 2;
        if (len >= 60) {
          const bytes = len - 59;
          len = 0;
          for (let b = 0; b < bytes; b++) len += src[i++] * 2 ** (8 * b);
        }
        len += 1;
        out.set(src.subarray(i, i + len), o);
        i += len;
        o += len;
        continue;
      }
      if (kind === 1) { len = ((tag >> 2) & 7) + 4; offset = ((tag >> 5) << 8) | src[i++]; }
      else {
        len = (tag >> 2) + 1;
        for (let b = 0; b < (kind === 2 ? 2 : 4); b++) offset += src[i++] * 2 ** (8 * b);
      }
      for (let n = 0; n < len; n++, o++) out[o] = out[o - offset];
    }
    return out;
  }

  // Runs of repeated numbers and packed bits, used for "which values are empty" and dictionary picks.
  function hybrid(buf, pos, width, count) {
    const out = [];
    while (out.length < count) {
      let head = 0, scale = 1, b;
      do { b = buf[pos++]; head += (b & 127) * scale; scale *= 128; } while (b & 128);
      if (head & 1) {
        const n = (head >> 1) * 8;
        for (let v = 0; v < n; v++) {
          let x = 0;
          for (let bit = 0; bit < width; bit++) {
            const at = v * width + bit;
            x |= ((buf[pos + (at >> 3)] >> (at & 7)) & 1) << bit;
          }
          if (out.length < count) out.push(x);
        }
        pos += (n * width) / 8;
      } else {
        let x = 0;
        for (let k = 0; k < Math.ceil(width / 8); k++) x |= buf[pos++] << (8 * k);
        for (let n = head >> 1; n > 0 && out.length < count; n--) out.push(x);
      }
    }
    return out;
  }

  const text = new TextDecoder();

  function plain(buf, type, count) {
    const view = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
    const out = new Array(count);
    let pos = 0;
    for (let i = 0; i < count; i++) {
      if (type === 0) out[i] = !!((buf[i >> 3] >> (i & 7)) & 1);
      else if (type === 1) { out[i] = view.getInt32(pos, true); pos += 4; }
      else if (type === 2) { out[i] = view.getBigInt64(pos, true); pos += 8; }
      else if (type === 4) { out[i] = view.getFloat32(pos, true); pos += 4; }
      else if (type === 5) { out[i] = view.getFloat64(pos, true); pos += 8; }
      else if (type === 6) {
        const n = view.getUint32(pos, true);
        out[i] = text.decode(buf.subarray(pos + 4, pos + 4 + n));
        pos += 4 + n;
      } else throw new Error("unreadable run file (value type " + type + ")");
    }
    return out;
  }

  function column(file, chunk, optional) {
    const meta = chunk[3], type = meta[1], codec = meta[4], total = meta[5];
    if (codec !== 0 && codec !== 1) throw new Error("unreadable run file (compression " + codec + ")");
    let pos = meta[11] > 0 ? Math.min(meta[11], meta[9]) : meta[9];
    let dictionary = null;
    const out = [];
    while (out.length < total) {
      const head = thrift(file, pos), page = head.value, kind = page[1];
      let body = file.subarray(head.end, head.end + page[3]);
      pos = head.end + page[3];
      if (kind === 3) throw new Error("unreadable run file (newer page format)");
      if (codec === 1) body = unsnappy(body, page[2]);
      if (kind === 2) { dictionary = plain(body, type, page[7][1]); continue; }
      if (kind !== 0) continue;
      const count = page[5][1], encoding = page[5][2];
      let filled = null, present = count;
      if (optional) {
        const n = new DataView(body.buffer, body.byteOffset, 4).getUint32(0, true);
        filled = hybrid(body, 4, 1, count);
        present = filled.reduce((a, b) => a + b, 0);
        body = body.subarray(4 + n);
      }
      let values;
      if (encoding === 0) values = plain(body, type, present);
      else if (encoding === 2 || encoding === 8) values = present ? hybrid(body, 1, body[0], present).map((i) => dictionary[i]) : [];
      else throw new Error("unreadable run file (encoding " + encoding + ")");
      let next = 0;
      for (let i = 0; i < count; i++) out.push(!filled || filled[i] ? values[next++] : null);
    }
    return out;
  }

  // Times come back as seconds since 1970, whole numbers as ordinary numbers, empty cells as null.
  function convert(values, element) {
    const stamp = element[10] && element[10][8];
    let perSecond = 0;
    if (stamp) perSecond = stamp[2][1] ? 1e3 : stamp[2][2] ? 1e6 : 1e9;
    else if (element[6] === 9) perSecond = 1e3;
    else if (element[6] === 10) perSecond = 1e6;
    return values.map((v) => {
      if (v === null) return null;
      const n = typeof v === "bigint" ? Number(v) : v;
      return perSecond ? n / perSecond : n;
    });
  }

  // data: ArrayBuffer or Uint8Array of one .parquet file. Returns {columnName: [values]}.
  function read(data) {
    const file = data instanceof Uint8Array ? data : new Uint8Array(data);
    const magic = (at) => text.decode(file.subarray(at, at + 4));
    if (file.length < 12 || magic(0) !== "PAR1" || magic(file.length - 4) !== "PAR1") throw new Error("not a run file");
    const size = new DataView(file.buffer, file.byteOffset + file.length - 8, 4).getUint32(0, true);
    const footer = thrift(file, file.length - 8 - size).value;
    const fields = footer[2].slice(1);
    if (fields.some((f) => f[5])) throw new Error("unreadable run file (nested columns)");
    const out = {};
    fields.forEach((f, i) => {
      const name = text.decode(f[4]);
      out[name] = [];
      for (const group of footer[4]) {
        for (const v of convert(column(file, group[1][i], f[3] === 1), f)) out[name].push(v);
      }
    });
    return out;
  }

  const api = { read };
  if (typeof module !== "undefined") module.exports = api;
  else window.Parquet = api;
})();
