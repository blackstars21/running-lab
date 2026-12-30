// The Log: morning check, after-run pain, rehab exercises and experiments, saved in this browser.
// The rules and saved shapes are the app's (log_tabs/); tests/test_web_log.py checks them against it.
"use strict";
(function () {
  // ---------- rules and sums (no page needed) ----------
  const PHYSIO = ["Tibialis raises", "Bent-knee calf raises", "Calf raises", "Resistance band ankle turning inwards"]; // log_common.py
  const DAY = 86400000;
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const GONE = [[null, "Not known yet"], [true, "Yes"], [false, "No"]];
  const goneLabel = (v) => GONE.find((g) => g[0] === v)?.[1] ?? "";

  const dayNumber = (iso) => Date.parse(iso + "T00:00:00Z") / DAY;
  const isoDay = (n) => new Date(n * DAY).toISOString().slice(0, 10);
  const longDate = (iso) => `${iso.slice(8, 10)} ${MONTHS[Number(iso.slice(5, 7)) - 1]} ${iso.slice(0, 4)}`;
  const need = (day) => { if (!day) throw new Error("Pick a date."); return day; };

  function newId() { // 32 hex characters, like Python's uuid4().hex
    const b = crypto.getRandomValues(new Uint8Array(16));
    b[6] = (b[6] & 15) | 64;
    b[8] = (b[8] & 63) | 128;
    return [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
  }

  function makeMorning(day, soreness, hours, tired) {
    const missing = [["soreness", soreness], ["tiredness", tired]].filter((x) => x[1] === null).map((x) => x[0]);
    if (missing.length) throw new Error(`Tap a number for ${missing.join(" and ")}.`);
    if (!(soreness >= 0 && soreness <= 10 && tired >= 0 && tired <= 10)) throw new Error("Soreness and tiredness must be from 0 to 10.");
    if (hours === null || !(hours >= 0 && hours <= 24)) throw new Error("Enter the hours you slept (0 to 24).");
    return { date: need(day), soreness, hours_slept: hours, tiredness: tired };
  }
  const byDate = (a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0);
  // One entry per day: a second save replaces the first. Oldest first.
  const putMorning = (entries, entry) => [...entries.filter((e) => e.date !== entry.date), entry].sort(byDate);

  function makePain(day, pain, where, km, shoes, gone) {
    where = where.trim();
    shoes = shoes.trim();
    if (!(pain >= 0 && pain <= 10)) throw new Error("Pain must be from 0 to 10.");
    if (pain > 0 && !where) throw new Error("Say where it hurts.");
    if (pain === 0 && (where || km !== null)) throw new Error("Pain is 0, but you filled in a place or kilometre. Move the pain slider, or clear those two boxes.");
    if (km !== null && !(km >= 0 && km <= 100)) throw new Error("The kilometre must be from 0 to 100.");
    if (pain === 0) gone = null; // nothing hurt, so there is nothing to follow up
    return { id: newId(), date: need(day), pain, where, start_km: km, shoes, gone_next_morning: gone };
  }

  // (Singapore date, km) of every run in runs_meta.json, as log_tabs/pain.py load_runs reads them.
  const painRuns = (meta) => meta.filter((m) => m.sport !== "walking").map((m) => [
    new Date(Date.parse(m.start_time_utc) + 8 * 3600000).toISOString().slice(0, 10),
    (m.treadmill_kmh ? (m.treadmill_kmh / 3.6) * m.duration_sec : m.distance_m) / 1000,
  ]);

  // Entries that belong to a long run (the longest run of its week). Oldest first.
  function longRunPain(entries, runs) {
    const longest = new Map();
    for (const [day, km] of runs) {
      const n = dayNumber(day), week = n - ((n + 3) % 7); // day 0 was a Thursday; weeks start Monday
      if (!longest.has(week) || km > longest.get(week)[0]) longest.set(week, [km, day]);
    }
    const longDays = new Map([...longest.values()].map(([km, day]) => [day, km]));
    return entries.filter((e) => longDays.has(e.date)).map((e) => ({ ...e, run_km: longDays.get(e.date) })).sort(byDate);
  }

  // What the pain chart draws. `place` is one of `places`, or "" for all.
  function painChart(entries, runs, place = "") {
    let rows = longRunPain(entries, runs);
    const places = [...new Set(rows.filter((e) => e.pain).map((e) => e.where.toLowerCase()))].sort();
    if (places.length > 1 && places.includes(place)) rows = rows.filter((e) => !e.pain || e.where.toLowerCase() === place);
    return { places, rows, started: rows.filter((e) => e.pain && e.start_km !== null) };
  }

  function makeRehab(day, exercise, sets, reps, weight, notes) {
    exercise = exercise.split(/\s+/).filter(Boolean).join(" ");
    if (!exercise) throw new Error("Say which exercise you did.");
    if (!sets || sets < 1 || !reps || reps < 1) throw new Error("Enter at least 1 set and 1 rep.");
    if (sets > 50 || reps > 500) throw new Error("At most 50 sets and 500 reps.");
    if (weight !== null && !(weight >= 0 && weight <= 500)) throw new Error("The weight must be from 0 to 500 kg.");
    return { id: newId(), date: need(day), exercise, sets: Math.trunc(sets), reps: Math.trunc(reps), weight_kg: weight, notes: notes.trim() };
  }
  // The physio's exercises in the order given, then any others used before, A to Z.
  function exerciseChoices(entries) {
    const used = [...new Set([...entries].reverse().map((e) => e.exercise))]
      .sort((a, b) => (a.toLowerCase() < b.toLowerCase() ? -1 : a.toLowerCase() > b.toLowerCase() ? 1 : 0));
    return [...new Set([...PHYSIO, ...used])];
  }

  function makeCard(question, change, measure, weeks, smallest) {
    const texts = [["your question", question], ["the one thing you change", change], ["how you will measure it", measure], ["the smallest difference that matters", smallest]];
    const missing = texts.filter((x) => !x[1].trim()).map((x) => x[0]);
    if (!weeks || weeks < 1) missing.push("how long it runs");
    if (missing.length) throw new Error(`Fill in ${missing.join(", ")}.`);
    if (weeks > 52) throw new Error("An experiment runs for at most 52 weeks.");
    return { id: newId(), question: question.trim(), change: change.trim(), measure: measure.trim(), weeks: Math.trunc(weeks), smallest_difference: smallest.trim(), started: null };
  }
  function startCard(saved, id, day) {
    const card = saved.find((c) => c.id === id);
    if (!card) throw new Error("Save the card before starting it.");
    if (card.started) throw new Error("This experiment has already started.");
    return saved.map((c) => (c.id === id ? { ...c, started: day } : c));
  }
  const endDate = (card) => isoDay(dayNumber(card.started) + card.weeks * 7 - 1);
  function cardStatus(card, day) {
    if (!card.started) return "Not started";
    const left = dayNumber(endDate(card)) - dayNumber(day) + 1;
    if (left <= 0) return `Finished on ${longDate(endDate(card))}`;
    return `Running: ${left} day(s) left, last day ${longDate(endDate(card))}`;
  }

  // ---------- saving ----------
  // Each log is kept under the app's file name, holding the same list the app writes to that file.
  const FILES = { morning: "morning_log.json", pain: "pain_log.json", rehab: "rehab_log.json", experiments: "experiments.json" };
  const keyOf = (log) => "running-lab:" + FILES[log];
  // A damaged log throws, so it is never silently overwritten.
  const real = () => (typeof window === "undefined" ? null : window.REAL); // real data: see store.js
  function load(log) {
    if (real()) {
      if (!Array.isArray(real().logs[log])) throw new Error("not a list");
      return structuredClone(real().logs[log]);
    }
    const text = localStorage.getItem(keyOf(log));
    const entries = text === null ? [] : JSON.parse(text);
    if (!Array.isArray(entries)) throw new Error("not a list");
    return entries;
  }
  // With real data, returns a promise of the server's note. The list on screen changes at once and is
  // put back if the save is refused.
  function save(log, entries) {
    if (!real()) return localStorage.setItem(keyOf(log), JSON.stringify(entries, null, 2));
    const before = load(log);
    real().logs[log] = entries;
    return window.Store.saveLog(log, before, entries).then(
      (out) => { real().logs[log] = out.entries; return out.message; },
      (e) => { real().logs[log] = before; throw e; });
  }

  const api = { PHYSIO, FILES, makeMorning, putMorning, makePain, painRuns, longRunPain, painChart, makeRehab, exerciseChoices, makeCard, startCard, endDate, cardStatus, load, save };
  if (typeof module !== "undefined") { module.exports = api; return; }

  // ---------- drawing ----------
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  const EASE = "cubic-bezier(.32,.72,0,1)"; // Rotate's sheet easing
  let today = "", current = "morning";

  // A short message that springs up over the page.
  let toastTimer;
  function toast(text) {
    const box = $("toast");
    box.textContent = text;
    box.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => box.classList.remove("show"), 2600);
  }

  // Runs `change` on the log as it is saved now (another window may have changed it), then saves.
  function write(log, change, message, errorBox) {
    let sent;
    try {
      sent = save(log, change(load(log)));
    } catch (e) {
      const text = e.name === "QuotaExceededError" || e.name === "SecurityError" ? "This browser would not save it." : e.message;
      if (errorBox) errorBox.textContent = text;
      else toast(text);
      return false;
    }
    if (errorBox) errorBox.textContent = "";
    toast(sent ? "Saving…" : message);
    draw(log);
    sent?.then((note) => { toast(`${message} ${note}`); draw(log); },
      (e) => { if (errorBox) errorBox.textContent = `Not saved: ${e.message}`; toast(`Not saved: ${e.message}`); draw(log); });
    return true;
  }

  // ----- the sheet used to delete an entry: it slides up as Rotate's sheets do -----
  let sliding;
  const narrow = () => !matchMedia("(min-width: 800px) and (min-height: 500px)").matches;
  const away = () => (narrow() && !calm() ? { transform: "translateY(100%)", opacity: 1 } : { transform: "none", opacity: 0 });
  const here = { transform: "none", opacity: 1 };
  function slide(from, to, duration, fill) {
    sliding?.cancel();
    sliding = $("sheet").animate?.([from, to], { duration, easing: EASE, fill });
    return sliding ? sliding.finished : Promise.resolve();
  }
  function openSheet() {
    const sheet = $("sheet");
    sheet.classList.remove("leaving");
    sheet.style.transform = "";
    if (!sheet.open) sheet.showModal();
    slide(away(), here, narrow() && !calm() ? 350 : 200);
  }
  // To the page the sheet is closed at once; only its picture still slides away.
  function shut() {
    const sheet = $("sheet");
    if (!sheet.open) return;
    const { transform, opacity } = getComputedStyle(sheet);
    sheet.style.transform = "";
    sheet.classList.add("leaving");
    sheet.close();
    slide({ transform, opacity }, away(), narrow() && !calm() ? 240 : 150, "forwards")
      .then(() => { sheet.classList.remove("leaving"); sliding?.cancel(); }, () => {});
  }
  function setUpSheet() {
    const sheet = $("sheet"), head = sheet.querySelector(".sheethead");
    sheet.addEventListener("cancel", (e) => { e.preventDefault(); shut(); });
    sheet.addEventListener("click", (e) => {
      if (e.target.closest("[data-shut]")) return shut();
      const box = sheet.getBoundingClientRect(); // a tap outside closes it
      if (e.target === sheet && (e.clientY < box.top || e.clientX < box.left || e.clientX > box.right)) shut();
    });
    // On a phone the top of the sheet follows the finger down. Far enough, or a flick, closes it.
    let from = null, last = null;
    head.addEventListener("pointerdown", (e) => {
      if (!narrow() || e.target.closest("button")) return;
      from = last = { y: e.clientY, t: e.timeStamp };
      head.setPointerCapture(e.pointerId);
    });
    head.addEventListener("pointermove", (e) => {
      if (!from) return;
      last = { y: e.clientY, t: e.timeStamp, speed: (e.clientY - last.y) / Math.max(e.timeStamp - last.t, 1) };
      sliding?.cancel();
      sheet.style.transform = `translateY(${Math.max(0, e.clientY - from.y)}px)`;
    });
    const end = (e) => {
      if (!from) return;
      const by = e.clientY - from.y, flick = e.timeStamp - last.t < 80 && last.speed > 0.5;
      from = null;
      if (e.type === "pointerup" && by > 6 && (flick || by > sheet.offsetHeight * 0.35)) return shut();
      const transform = getComputedStyle(sheet).transform;
      sheet.style.transform = "";
      slide({ transform, opacity: 1 }, here, calm() ? 0 : 300);
    };
    head.addEventListener("pointerup", end);
    head.addEventListener("pointercancel", end);
    $("sheet-go").addEventListener("click", () => {
      const log = sheet.dataset.log, chosen = $("sheet-pick").value;
      const key = log === "morning" ? "date" : "id";
      shut();
      write(log, (entries) => entries.filter((e) => e[key] !== chosen), "Deleted.");
    });
  }
  const DELETE_LABEL = {
    morning: (e) => e.date,
    pain: (e) => `${e.date} · pain ${e.pain} ${e.where}`,
    rehab: (e) => `${e.date} · ${e.exercise} · ${e.sets}×${e.reps}`,
    experiments: (e) => e.question,
  };
  function askDelete(log) {
    const key = log === "morning" ? "date" : "id";
    $("sheet").dataset.log = log;
    $("sheet-pick").innerHTML = load(log).reverse().map((e) => `<option value="${esc(e[key])}">${esc(DELETE_LABEL[log](e))}</option>`).join("");
    openSheet();
  }

  // ----- the forms, built once so half-typed words stay while you look elsewhere -----
  const field = (label, control) => `<label class="field">${label}${control}</label>`;
  const number = (name, max, step, hint, min = 0) => `<input type="number" name="${name}" min="${min}" max="${max}" step="${step}" inputmode="decimal" placeholder="${hint}">`;
  const text = (name, hint) => `<input type="text" name="${name}" placeholder="${hint}" autocomplete="off">`;
  const dateInput = () => '<input type="date" name="date" required>';
  const chips = (name, label, values, cls) => `<fieldset class="${cls}" data-name="${name}"><legend class="field">${label}</legend>${values.map(([v, words]) =>
    `<button type="button" class="glass" data-v="${v}" aria-pressed="false">${words}</button>`).join("")}</fieldset>`;
  const scores = Array.from({ length: 11 }, (_, i) => [i, i]);
  const form = (log, body, button) => `<form class="card form" data-log="${log}" novalidate>${body}<p class="error" role="alert"></p><button type="submit" class="glass primary">${button}</button></form>`;
  const history = (log) => `<div id="${log}-list"></div>`;

  const PAGES = {
    morning: form("morning", field("Date", dateInput())
      + chips("soreness", "Soreness (0 = none, 10 = worst)", scores, "score")
      + field("Hours slept", number("hours", 24, 0.5, "e.g. 7.5"))
      + chips("tired", "How tired do you feel? (0 = fresh, 10 = exhausted)", scores, "score")
      + '<p class="note">Saving a second time for the same date replaces the first.</p>', "Save") + history("morning"),
    pain: '<div id="waiting"></div><h2 class="section-h">Log a run</h2>' + form("pain", field("Run date", dateInput())
      + field('Pain (0 = none, 10 = worst): <b id="pain-value">0</b>', '<input type="range" name="pain" min="0" max="10" step="1" value="0">')
      + field("Where does it hurt?", text("where", "e.g. left knee"))
      + field("Kilometre where it started", number("km", 100, 0.5, "optional, e.g. 3.5"))
      + field("Shoes", text("shoes", ""))
      + chips("gone", "Gone by the next morning?", GONE.map(([v, words]) => [String(v), words]), "choice"), "Save") + history("pain"),
    rehab: form("rehab", field("Exercise", '<select name="picked"></select>')
      + `<div id="new-name" hidden>${field("Exercise name", text("name", "e.g. calf raise"))}</div>`
      + field("Date", dateInput())
      + `<div class="inputs">${field("Sets", number("sets", 50, 1, "e.g. 3", 1))}${field("Reps (per set)", number("reps", 500, 1, "e.g. 12", 1))}</div>`
      + field("Weight in kg (leave empty for body weight)", number("weight", 500, 0.5, "body weight"))
      + field("Notes", '<textarea name="notes" rows="3" placeholder="e.g. left side only, felt stiff"></textarea>'), "Save") + history("rehab"),
    experiments: form("experiments", field("My question", text("question", "e.g. Do slow reps help my calves?"))
      + field("The one thing I change", text("change", "e.g. 3 seconds to lower each rep"))
      + field("How I will measure it", text("measure", "e.g. most calf raises in one set, Sundays"))
      + field("How long it runs (weeks)", number("weeks", 52, 1, "e.g. 6", 1))
      + field("Smallest difference that would matter to me", text("smallest", "e.g. 3 more reps"))
      + '<p class="note">Save the card first. Once an experiment starts, its card can\'t be edited.</p>', "Save card") + history("experiments"),
  };
  const formOf = (log) => document.querySelector(`form[data-log="${log}"]`);
  const NEW = "Something new…";

  const press = (group, value) => group.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === String(value))));
  const pressed = (f, name) => f.querySelector(`[data-name="${name}"] [aria-pressed="true"]`)?.dataset.v;
  const numberOf = (input) => {
    if (input.validity.badInput) throw new Error("One of the number boxes does not hold a number.");
    return input.value === "" ? null : Number(input.value);
  };

  // Morning shows what is saved for the chosen day, or blank.
  function fillMorning(entries) {
    const f = formOf("morning");
    const saved = entries.find((e) => e.date === f.date.value) || {};
    press(f.querySelector('[data-name="soreness"]'), saved.soreness);
    press(f.querySelector('[data-name="tired"]'), saved.tiredness);
    f.hours.value = saved.hours_slept ?? "";
  }

  const SUBMIT = {
    morning: (f) => {
      const score = (name) => (pressed(f, name) === undefined ? null : Number(pressed(f, name)));
      const entry = makeMorning(f.date.value, score("soreness"), numberOf(f.hours), score("tired"));
      return [(entries) => putMorning(entries, entry), "Saved."];
    },
    pain: (f) => {
      const gone = { true: true, false: false }[pressed(f, "gone")] ?? null;
      const entry = makePain(f.date.value, Number(f.pain.value), f.where.value, numberOf(f.km), f.shoes.value, gone);
      return [(entries) => [...entries, entry], "Saved."];
    },
    rehab: (f) => {
      const name = f.picked.value === NEW ? f.elements.name.value : f.picked.value;
      const entry = makeRehab(f.date.value, name, numberOf(f.sets), numberOf(f.reps), numberOf(f.weight), f.notes.value);
      return [(entries) => [...entries, entry], "Saved."];
    },
    experiments: (f) => {
      const card = makeCard(f.question.value, f.change.value, f.measure.value, numberOf(f.weeks), f.smallest.value);
      return [(cards) => [...cards, card], "Card saved. You can start it below."];
    },
  };

  // More than four columns do not fit a phone, so there each entry is stacked and every value says what it is.
  const table = (heads, rows) => `<div class="card scroll"><table class="log-table${heads.length > 4 ? " stack" : ""}"><thead><tr>${heads.map((h) => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.map((r) =>
    `<tr>${r.map((c, i) => `<td data-h="${heads[i]}"${String(c ?? "").length > 18 ? ' class="long"' : ""}>${c === null ? "—" : esc(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  const deleteButton = '<button type="button" class="glass wide" data-delete>Delete a wrong entry</button>';
  const historyHtml = (entries, empty, heads, row) => '<h2 class="section-h">History</h2>' + (entries.length
    ? table(heads, entries.map(row)) + deleteButton : `<p class="rest">${empty}</p>`);
  const newestFirst = (entries) => [...entries].sort((a, b) => byDate(b, a));

  const DRAW = {
    morning: (entries) => {
      $("morning-list").innerHTML = historyHtml([...entries].reverse(), "No mornings logged yet. Saved entries appear here.",
        ["Date", "Soreness", "Hours slept", "Tiredness"], (e) => [e.date, e.soreness, e.hours_slept, e.tiredness]);
      fillMorning(entries);
    },
    pain: (entries) => {
      const waiting = entries.filter((e) => e.pain > 0 && e.gone_next_morning === null);
      $("waiting").innerHTML = waiting.length ? '<h2 class="section-h">Was it gone the next morning?</h2>' + waiting.map((e) =>
        `<div class="card"><b>${esc(e.date)} · ${esc(e.where)} · pain ${e.pain}</b><div class="parts"><button type="button" class="glass" data-gone="true" data-id="${esc(e.id)}">Yes, gone</button><button type="button" class="glass" data-gone="false" data-id="${esc(e.id)}">No, still there</button></div></div>`).join("") : "";
      const f = formOf("pain");
      if (!f.shoes.dataset.typed) f.shoes.value = entries.length ? entries[entries.length - 1].shoes : "";
      $("pain-list").innerHTML = (entries.length ? '<h2 class="section-h">Where pain starts on long runs</h2><div id="pain-chart"></div>'
        + historyHtml(newestFirst(entries), "", ["Date", "Pain", "Where", "From km", "Shoes", "Gone next morning"],
          (e) => [e.date, e.pain, e.where, e.start_km, e.shoes, e.pain ? goneLabel(e.gone_next_morning) : ""])
        : '<p class="rest">No runs logged yet. Your history and pain chart appear here.</p>');
      if (entries.length) drawChart(entries);
    },
    rehab: (entries) => {
      const f = formOf("rehab"), was = f.picked.value;
      const choices = [...exerciseChoices(entries), NEW];
      f.picked.innerHTML = choices.map((c) => `<option>${esc(c)}</option>`).join("");
      if (choices.includes(was)) f.picked.value = was;
      $("new-name").hidden = f.picked.value !== NEW;
      $("rehab-list").innerHTML = historyHtml(newestFirst(entries), "No exercises logged yet. Saved entries appear here.",
        ["Date", "Exercise", "Sets", "Reps", "kg", "Notes"], (e) => [e.date, e.exercise, e.sets, e.reps, e.weight_kg, e.notes]);
    },
    experiments: (cards) => {
      let out = "";
      if (cards.length) {
        out = '<h2 class="section-h">My cards</h2>';
        if (cards.some((c) => c.started && endDate(c) >= today)) out += '<p class="card">An experiment is running. Starting another now makes it hard to tell which change did what.</p>';
        out += [...cards].reverse().map((c) => `<div class="card exp"><b>${esc(cardStatus(c, today))}</b><dl>${[
          ["Question", c.question], ["The one thing I change", c.change], ["How I will measure it", c.measure],
          ["How long", `${c.weeks} week(s)`], ["Smallest difference that matters", c.smallest_difference],
        ].map(([label, value]) => `<dt>${label}</dt><dd>${esc(value)}</dd>`).join("")}</dl>${c.started ? "" : `<button type="button" class="glass wide" data-start="${esc(c.id)}">Start experiment</button>`}</div>`).join("") + deleteButton;
      }
      $("experiments-list").innerHTML = out;
    },
  };

  function draw(log) {
    let entries;
    try {
      entries = load(log);
      DRAW[log](entries);
    } catch {
      formOf(log).hidden = true;
      $(log + "-list").innerHTML = `<p class="rest">The saved ${esc(FILES[log])} in this browser can't be read. Nothing has been changed.</p>`;
      return;
    }
    formOf(log).hidden = false;
  }

  // ----- the pain chart -----
  let runs = null, place = "", drawnFor = 0;
  async function drawChart(entries) {
    const mine = ++drawnFor;
    try {
      if (!runs) {
        runs = painRuns(await window.Runs.loadAll()); // saved runs and history, as log_tabs/pain.py
      }
    } catch {
      if (mine === drawnFor && $("pain-chart")) $("pain-chart").innerHTML = '<p class="rest">The chart needs your runs, which cannot load when the page is opened on its own. Double-click <b>Open Running Lab</b> in the web folder.</p>';
      return;
    }
    const box = $("pain-chart");
    if (mine !== drawnFor || !box) return;
    const d = painChart(entries, runs, place);
    let out = d.places.length > 1 ? field("Show pain in", `<select id="place"><option value="">All places</option>${d.places.map((p) => `<option${p === place ? " selected" : ""}>${esc(p)}</option>`).join("")}</select>`) : "";
    if (!d.rows.length) {
      box.innerHTML = out + '<p class="rest">Nothing to chart yet. It needs a pain log entry on the same date as a long run (your longest run of that week) that has been uploaded.</p>';
      return;
    }
    const W = 340, H = 220, LEFT = 26, RIGHT = 12, TOP = 10, BOTTOM = 24;
    const days = d.rows.map((e) => dayNumber(e.date)), first = Math.min(...days), last = Math.max(...days);
    const top = Math.max(1, ...d.rows.map((e) => e.run_km), ...d.started.map((e) => e.start_km)) * 1.08;
    const x = (iso) => LEFT + 12 + (last === first ? 0.5 : (dayNumber(iso) - first) / (last - first)) * (W - LEFT - RIGHT - 24);
    const y = (km) => H - BOTTOM - (km / top) * (H - TOP - BOTTOM);
    const step = Math.max(1, Math.ceil(top / 5));
    let marks = "";
    for (let km = 0; km <= top; km += step) marks += `<line x1="${LEFT}" x2="${W - RIGHT}" y1="${y(km)}" y2="${y(km)}" class="grid"/><text x="${LEFT - 5}" y="${y(km) + 3}" text-anchor="end">${km}</text>`;
    for (const n of [...new Set([first, Math.round((first + last) / 2), last])]) marks += `<text x="${x(isoDay(n))}" y="${H - 8}" text-anchor="middle">${longDate(isoDay(n)).slice(0, 6)}</text>`;
    const said = (e) => `${longDate(e.date)}: ran ${e.run_km.toFixed(1)} km` + (e.pain ? `, ${e.pain}/10 ${e.where}${e.start_km === null ? "" : ` from km ${e.start_km.toFixed(1)}`}${e.shoes ? `, ${e.shoes}` : ""}` : ", no pain");
    for (const e of d.rows) marks += `<line x1="${x(e.date) - 7}" x2="${x(e.date) + 7}" y1="${y(e.run_km)}" y2="${y(e.run_km)}" class="ran" data-say="${esc(said(e))}"/>`;
    for (const e of d.started) marks += `<circle cx="${x(e.date)}" cy="${y(e.start_km)}" r="5" class="hurt" data-say="${esc(said(e))}"/>`;
    out += `<div class="card"><div class="key"><span class="k-ran">— How far you ran</span><span class="k-hurt">● Where pain started</span></div>
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Kilometre where pain started on each long run">${marks}</svg>
      <p id="pain-said" class="note">Kilometres up the side. Tap a mark to read it.</p></div>`;
    if (d.started.length < 6) out += `<p class="note warn">Only ${d.started.length} long run(s) with a pain starting point. That is too few to show a trend.</p>`;
    box.innerHTML = out;
  }

  // ----- events -----
  function setUp() {
    for (const [log, html] of Object.entries(PAGES)) $(log).innerHTML = html;
    if (location.protocol === "file:") $("log-warn").hidden = false;
    press(formOf("pain").querySelector('[data-name="gone"]'), "null");
    const root = $("log");
    root.addEventListener("submit", (e) => {
      e.preventDefault();
      const f = e.target, log = f.dataset.log, error = f.querySelector(".error");
      try {
        const [change, message] = SUBMIT[log](f);
        if (write(log, change, message, error) && log === "pain") delete f.shoes.dataset.typed;
      } catch (err) {
        error.textContent = err.message;
      }
    });
    root.addEventListener("click", (e) => {
      const b = e.target.closest("button"), mark = e.target.closest("[data-say]");
      if (mark) $("pain-said").textContent = mark.dataset.say;
      if (!b) return;
      if (b.closest("fieldset")) press(b.closest("fieldset"), b.dataset.v);
      else if ("delete" in b.dataset) askDelete(current);
      else if (b.dataset.gone) write("pain", (entries) => entries.map((x) => (x.id === b.dataset.id ? { ...x, gone_next_morning: b.dataset.gone === "true" } : x)), "Saved.");
      else if (b.dataset.start) write("experiments", (cards) => startCard(cards, b.dataset.start, today), "Experiment started.");
    });
    root.addEventListener("input", (e) => {
      if (e.target.name === "pain") $("pain-value").textContent = e.target.value;
      if (e.target.name === "shoes") e.target.dataset.typed = "1";
    });
    root.addEventListener("change", (e) => {
      if (e.target.name === "picked") $("new-name").hidden = e.target.value !== NEW;
      if (e.target.name === "date" && e.target.form.dataset.log === "morning") draw("morning"); // that day's saved answers
      if (e.target.id === "place") { place = e.target.value; draw("pain"); }
    });
    // Another window saved something.
    addEventListener("storage", () => { if (!$("log").hidden) draw(current); });
    setUpSheet();
  }

  let ready = false;
  // Shows one of the four logs. The date boxes move to a new day when the day changes.
  function open(log, day) {
    if (!ready) { ready = true; setUp(); }
    current = log;
    today = day;
    for (const name of Object.keys(PAGES)) $(name).hidden = name !== log;
    const date = formOf(log).elements.date;
    if (date && date.dataset.started !== day) date.value = date.dataset.started = day;
    draw(log);
  }
  window.Log = { ...api, open, shut: () => { if (ready) shut(); } };
})();
