// The half-marathon plan and its sums: a copy of the Race code in app.py, run on the phone.
// Change the plan in both places until the Streamlit app is retired (tests/test_web_race.py checks they agree).
// Dates are "YYYY-MM-DD" strings in Singapore time. Plain script, so index.html opens by double-click.
(function (root) {
  "use strict";

  const RACE_DATE = "2027-03-21";
  const RACE_NAME = "2XU Half Marathon";
  const PLAN_START = "2026-12-14"; // Monday of week 1

  // [threshold, easy, long, long km, tag], week by week
  const DONE = "✓ Done"; // week 1's threshold was run early, on Sat 12 Dec
  const CAL = "Calibration"; // replaces that week's Tuesday threshold run (weeks 4, 8 and 13)
  const WEEKS = [
    [DONE, "20 min", "8 km", 8, ""],
    ["4 × 1 km", "25 min", "8 km", 8, ""],
    ["5 × 1 km", "30 min", "9 km", 9, ""],
    [CAL, "25 min", "7 km", 7, "Easier week"],
    ["5 × 1 km", "30 min", "9 km, last 2 @ 7:00", 9, ""],
    ["5 × 1 km", "35 min", "10 km, last 3 @ 7:00", 10, ""],
    ["3 × 2 km", "35 min", "11 km, last 3 @ 7:00", 11, ""],
    [CAL, "30 min", "9 km", 9, "Easier week"],
    ["3 × 2 km", "40 min", "12 km, last 4 @ 7:00", 12, ""],
    ["5 × 1 km", "40 min", "13.5 km, last 5 @ 7:00", 13.5, "Goal check"],
    ["3 × 2 km", "45 min", "15 km, last 6 @ 7:00", 15, ""],
    ["4 × 1 km", "45 min", "17 km, last 8 @ 7:00", 17, ""],
    [CAL, "30 min", "12 km, last 3 @ 7:00", 12, "Taper"],
    ["2 × 1 km", "20 min", "RACE", 21.1, "Race week"],
  ];
  const REP_KMH = { "1 km": 10.7, "2 km": 10.5 };
  const EASY_KMH = 8.5, EASY_HR = [140, 153], THRESHOLD_HR_CAP = 178;
  const HOW = [
    ["Threshold", "Tuesday", "#F0624D",
      [`Warm up 10 min at ${EASY_KMH} km/h`, ...Object.entries(REP_KMH).map(([rep, kmh]) => `${rep} reps at ${kmh} km/h`),
        "2 min easy at 6.0 km/h between reps", "Cool down 5 min", `Treadmill, 1% incline · HR cap ${THRESHOLD_HR_CAP}`]],
    ["Easy Z2", "Thursday", "#5BB5E8",
      [`Heart rate ${EASY_HR[0]}–${EASY_HR[1]} bpm`, `Never above ${EASY_HR[1]}`, `Indoors, start at ${EASY_KMH} km/h`]],
    ["Calibration", "Tuesday · W4, W8, W13", "#F2B84B",
      ["Replaces that week's threshold run. About 25 min on the treadmill, 1% incline",
        "5 min easy, then 5 min stages back-to-back at 8.5 → 9.5 → 10.5 → 11.5 km/h",
        "Upload it in More, then add it under Calibrate there to refresh your pace targets"]],
    ["Long run", "Saturday or Sunday", "#6FD39A",
      [`Easy, heart rate under ${EASY_HR[1]}`, "“Last X @ 7:00” means finish with X km at 7:00/km", "Heart rate may go higher there"]],
  ];
  const RULES = [
    "Tired or sore: drop the threshold run first.",
    "Soleus pain that changes your stride, or lasts to the next morning: don't increase that week, tell your physio.",
    "No heavy legs the day before a threshold or long run.",
    "Week 10: if 7:00 pace feels hard, or heart rate goes past 167, treat 2:30 as a stretch goal.",
    "Runs over 75 min: practise drinking and gels.",
  ];

  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const ENTITIES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#x27;" };
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ENTITIES[c]);

  // Calendar arithmetic is done in UTC, so the phone's own time zone never shifts a day.
  const toMs = (day) => Date.parse(day + "T00:00:00Z");
  const daysBetween = (from, to) => Math.round((toMs(to) - toMs(from)) / 864e5);
  const addDays = (day, n) => new Date(toMs(day) + n * 864e5).toISOString().slice(0, 10);
  const weekday = (day) => (new Date(toMs(day)).getUTCDay() + 6) % 7; // Monday is 0
  const dayMonth = (day) => `${Number(day.slice(8))} ${MONTHS[Number(day.slice(5, 7)) - 1]}`;

  const sgDate = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Singapore", year: "numeric", month: "2-digit", day: "2-digit" });
  const todayInSingapore = (now = new Date()) => sgDate.format(now);

  function paceStr(kmh) {
    const total = Math.round(3600 / kmh);
    return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
  }

  // 0-based plan week containing the day. Before the plan starts: 0. After the race: null.
  function weekIndex(today) {
    if (today > RACE_DATE) return null;
    return Math.max(0, Math.min(WEEKS.length - 1, Math.floor(daysBetween(PLAN_START, today) / 7)));
  }

  // The plan's session for one day, or null if there is none.
  function plannedRun(day) {
    if (day < PLAN_START || day > RACE_DATE) return null;
    const cur = weekIndex(day);
    const [thr, easy, lng] = WEEKS[cur];
    const raceWeek = cur === WEEKS.length - 1;
    const dow = weekday(day);
    if (dow === 1 && thr === CAL) {
      return { name: "Calibration", what: "25 min", color: "#F2B84B", pace: "8.5 → 11.5 km/h", pace_sub: "5 min stages",
        hr: "No target", hr_sub: "the plan sets none", note: "5 min easy, then four 5 min stages. Treadmill, 1% incline." };
    }
    if (dow === 1 && thr !== DONE) {
      const kmh = REP_KMH[thr.split("× ")[1]];
      return { name: "Threshold", what: thr, color: "#F0624D", pace: kmh ? `${paceStr(kmh)} /km` : "Not set",
        pace_sub: kmh ? `${kmh} km/h for each rep` : "the plan gives no pace for this",
        hr: `Up to ${THRESHOLD_HR_CAP} bpm`, hr_sub: "",
        note: `Warm up 10 min at ${EASY_KMH} km/h. 2 min easy between reps. Cool down 5 min. Treadmill, 1% incline.` };
    }
    if (dow === 3) {
      return { name: "Easy Z2", what: easy, color: "#5BB5E8", pace: `${paceStr(EASY_KMH)} /km`,
        pace_sub: `to start, ${EASY_KMH} km/h`, hr: `${EASY_HR[0]}–${EASY_HR[1]} bpm`,
        hr_sub: `never above ${EASY_HR[1]}`, note: "Indoors. Let your heart rate decide the pace." };
    }
    if (day === RACE_DATE) {
      return { name: RACE_NAME, what: "Race day", color: "#ECEAE4", pace: "7:00 /km", pace_sub: "7:10–7:15 for the first 3 km",
        hr: "No target", hr_sub: "the plan sets none", note: "The kilometre plan is on the Race tab." };
    }
    if (dow >= 5 && !raceWeek) {
      const [dist, rest = ""] = lng.split(", last ");
      const last = rest.split(" @")[0];
      return { name: "Long run", what: dist, color: "#6FD39A",
        pace: last ? `7:00 /km for the last ${last} km` : "Easy",
        pace_sub: last ? "easy before that" : "the plan sets no pace, go by heart rate",
        hr: `Under ${EASY_HR[1]} bpm`, hr_sub: last ? `may go higher in the last ${last} km` : "",
        note: dow === 5 ? "Planned for today or tomorrow." : "Only if you didn't run it yesterday." };
    }
    return null;
  }

  // The card for today's planned run, saying so if one is already logged. Empty on a day without one.
  function todaysRunHtml(today, runs = []) {
    const p = plannedRun(today);
    if (!p) return "";
    const km = runs.filter((m) => m.sport !== "walking" && todayInSingapore(new Date(m.start_time_utc)) === today)
      .reduce((a, m) => a + m.distance_m, 0) / 1000;
    const fixed = km && (root.Runs || require("./runs.js")).pyFixed(km, 1); // runs.js loads after this file
    const logged = km ? `<div class="rc-status">Already logged today: ${fixed} km.</div>` : "";
    const box = (label, value, sub) => `<div><span>${label}</span><b>${esc(value)}</b><small>${esc(sub)}</small></div>`;
    return `<div class="hero trun" style="--zc:${p.color}"><div class="hero-zone"><i></i><b>${esc(p.name)}</b></div>`
      + `<div class="trun-what">${esc(p.what)}</div>`
      + `<div class="rc-goal">${box("Pace", p.pace, p.pace_sub)}${box("Heart rate", p.hr, p.hr_sub)}</div>`
      + `<div class="rc-status">${esc(p.note)}</div>${logged}</div>`;
  }

  // This week's three sessions. Empty after the race.
  function raceWeekHtml(today) {
    const cur = weekIndex(today);
    if (cur === null) return "";
    const [thr, easy, lng, , tag] = WEEKS[cur];
    const start = addDays(PLAN_START, 7 * cur);
    const label = today < PLAN_START ? "Up next" : "This week";
    const extra = tag ? `<span class="rc-tag">${esc(tag)}</span>` : "";
    const sessions = cur === WEEKS.length - 1
      ? [["Tue", "Threshold", "2 × 1 km", "#F0624D"], ["Thu", "Easy", "20 min", "#5BB5E8"], ["Sun 21 Mar", "Race", "21.1 km", "#ECEAE4"]]
      : [[thr === DONE ? "Sat 12 Dec" : "Tue", thr === CAL ? "Calibration" : "Threshold",
          thr === CAL ? "25 min" : thr, thr === CAL ? "#F2B84B" : "#F0624D"],
        ["Thu", "Easy Z2", easy, "#5BB5E8"],
        ["Sat / Sun", "Long run", lng, "#6FD39A"]];
    const rows = sessions.map(([d, w, v, c]) =>
      `<div class="rc-sess" style="--rc:${c}"><div class="rc-day">${esc(d)}</div>`
      + `<div class="rc-what"><b>${esc(w)}</b><span>${esc(v)}</span></div></div>`).join("");
    return `<div class="section-h">${label} · W${cur + 1}</div>`
      + `<div class="rc-now"><div class="rc-now-h">Week of ${dayMonth(start)} ${extra}</div>${rows}</div>`;
  }

  function heroHtml(today) {
    const daysLeft = daysBetween(today, RACE_DATE);
    const cur = weekIndex(today);
    const count = daysLeft > 0 ? `<span class="rc-big">${daysLeft}</span><span class="rc-unit"> days to go</span>`
      : daysLeft === 0 ? '<span class="rc-big">Today</span>' : '<span class="rc-unit">Race done. Well run.</span>';
    const status = cur === null ? "" : today < PLAN_START ? `Plan starts Mon ${dayMonth(PLAN_START)}` : `Now in week ${cur + 1} of ${WEEKS.length}`;
    return `<div class="hero race-hero"><div class="hero-zone"><b>${esc(RACE_NAME)}</b> · Sun ${dayMonth(RACE_DATE)} ${RACE_DATE.slice(0, 4)}</div>`
      + `<div class="hero-row">${count}</div>`
      + `<div class="rc-goal"><div><span>Goal</span><b>under 2:30</b></div>`
      + `<div><span>Race pace</span><b>7:00 /km</b></div></div>`
      + `<div class="rc-status">${status}</div></div>`;
  }

  const howHtml = () => HOW.map(([n, d, c, pts]) =>
    `<div class="rc-how" style="--rc:${c}"><div class="rc-how-h"><b>${esc(n)}</b><span>${esc(d)}</span></div>`
    + `<ul>${pts.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>`).join("");

  function barsHtml(today) {
    const cur = weekIndex(today);
    const top = Math.max(...WEEKS.slice(0, -1).map((w) => w[3]));
    const bars = WEEKS.map(([, , , km, tag], i) => {
      if (i === WEEKS.length - 1) {
        return `<div class="rc-bar${i === cur ? " now" : ""}"><i class="race" style="height:100%"></i><small>W${i + 1}</small></div>`;
      }
      const cls = i === cur ? " now" : cur !== null && i < cur ? " past" : "";
      const dim = tag === "Easier week" || tag === "Taper" ? "easy" : "";
      return `<div class="rc-bar${cls}"><em>${km}</em><i class="${dim}" style="height:${(km / top * 78).toFixed(0)}%"></i>`
        + `<small>W${i + 1}</small></div>`;
    }).join("");
    return `<div class="rc-bars">${bars}</div>`
      + '<div class="rc-note">Long run distance in km. Lighter bars are easier or taper weeks; the tall bar is race day (21.1 km).</div>';
  }

  function weeksHtml(today) {
    const cur = weekIndex(today);
    return WEEKS.map(([thr, easy, lng, , tag], i) => {
      const start = addDays(PLAN_START, 7 * i);
      const state = cur === null ? "" : i === cur ? " now" : i < cur ? " past" : "";
      const tagHtml = tag ? `<span class="rc-tag">${esc(tag)}</span>` : "";
      const body = i === WEEKS.length - 1
        ? '<div><span>Tue</span>2 × 1 km</div><div><span>Thu</span>20 min easy</div><div><span>Sun 21 Mar</span><b>RACE</b></div>'
        : `<div><span>Threshold</span>${thr === CAL ? "<b>Calibration</b>" : esc(thr)}</div>`
          + `<div><span>Easy</span>${esc(easy)}</div><div><span>Long</span>${esc(lng)}</div>`;
      return `<div class="rc-week${state}"><div class="rc-wk"><b>W${i + 1}</b><span>${dayMonth(start)}</span></div>`
        + `<div class="rc-body">${body}${tagHtml}</div></div>`;
    }).join("");
  }

  const splitHtml = () => '<div class="rc-split">'
    + '<div><span>km 0–3</span><b>7:10–7:15</b><small>/km, hold back</small></div>'
    + '<div><span>km 3–18</span><b>≈ 7:00</b><small>/km, settle in</small></div>'
    + '<div><span>km 18–end</span><b>Go</b><small>only if comfortable</small></div></div>';

  const rulesHtml = () => '<ul class="rc-rules">' + RULES.map((r) => `<li>${esc(r)}</li>`).join("") + "</ul>";

  const api = { RACE_DATE, RACE_NAME, PLAN_START, WEEKS, RULES, REP_KMH, EASY_KMH, weekIndex, todayInSingapore, plannedRun, todaysRunHtml, raceWeekHtml, heroHtml, howHtml, barsHtml, weeksHtml, splitHtml, rulesHtml };
  if (typeof module !== "undefined") module.exports = api;
  else root.Race = api;
})(this);
