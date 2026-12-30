// Draws the Race tab and switches tabs. The Today tab is in today.js, the Plan tab is in plan.js, the Training tab in training.js and runs.js, the Coach tab in coach.js, the Log in log.js.
"use strict";
(function () {
  const $ = (id) => document.getElementById(id);
  const tabs = [...document.querySelectorAll("nav.tabs a")];
  // opened from the Home Screen (style.css moves the tab bar to the bottom edge)
  if (navigator.standalone || matchMedia("(display-mode: standalone)").matches) document.documentElement.classList.add("standalone");
  // ?date=2027-03-21 shows the page as it will look on that day. Only for checking.
  const asked = new URLSearchParams(location.search).get("date") || "";
  const testDay = /^\d{4}-\d{2}-\d{2}$/.test(asked) && !Number.isNaN(Date.parse(asked)) ? asked : "";
  let drawn = "", runs = []; // saved runs, once loaded

  function draw() {
    const today = testDay || Race.todayInSingapore();
    if (today === drawn) return;
    drawn = today;
    const run = Race.todaysRunHtml(today, runs);
    const week = Race.raceWeekHtml(today); // empty once the race is over
    $("hero").innerHTML = Race.heroHtml(today);
    $("today-run").innerHTML = run || (week ? '<p class="rest">No run planned today.</p>' : "");
    $("today-h").hidden = !run && !week;
    $("this-week").innerHTML = week;
    $("how").innerHTML = Race.howHtml();
    $("bars").innerHTML = Race.barsHtml(today);
    $("weeks").innerHTML = Race.weeksHtml(today);
    $("split").innerHTML = Race.splitHtml();
    $("rules").innerHTML = Race.rulesHtml();
    $("test-day").hidden = !testDay;
    $("test-day").textContent = testDay ? `Showing ${testDay}, not today` : "";
    // "Already logged today" needs the runs. Without them (page opened on its own) the card just leaves it out.
    Today.runs().then((list) => { runs = list; $("today-run").innerHTML = Race.todaysRunHtml(today, runs) || $("today-run").innerHTML; }, () => {});
  }

  // Moves a bar's capsule to the current tab. As in Rotate, it stretches while it slides.
  function moveDrop(bar, to) {
    const at = bar.dataset.at;
    if (at === String(to)) return;
    bar.style.setProperty("--at", to);
    if (at !== undefined) {
      bar.classList.add("moves"); // not on the first draw, so nothing slides as the page opens
      if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
        bar.querySelector("i").animate?.([{ scale: "1" }, { scale: "1.14 .92", offset: 0.3 }, { scale: "1" }], { duration: 420, easing: "ease-out" });
      }
    }
    bar.dataset.at = to;
  }

  const [appBar, logBar] = [$("app-tabs"), $("log-tabs")];
  const [toApp, toLog] = document.querySelectorAll(".switch a");
  function show() {
    const name = location.hash === "#log" ? toLog.hash.slice(1) : tabs.some((a) => a.hash === location.hash) ? location.hash.slice(1) : "today";
    const link = tabs.find((a) => a.hash === "#" + name);
    const bar = link.parentElement, log = bar === logBar;
    for (const a of tabs) a.setAttribute("aria-current", a === link ? "page" : "false");
    // The App and Log pills each go back to the tab you left.
    (log ? toLog : toApp).hash = name;
    toApp.setAttribute("aria-current", log ? "false" : "page");
    toLog.setAttribute("aria-current", log ? "page" : "false");
    appBar.hidden = log;
    logBar.hidden = !log;
    moveDrop(bar, [...bar.querySelectorAll("a")].indexOf(link));
    $("today").hidden = name !== "today";
    $("race").hidden = name !== "race";
    $("plan-tab").hidden = name !== "plan";
    $("training").hidden = name !== "training";
    $("log").hidden = !log;
    $("more").hidden = name !== "more";
    $("coach-tab").hidden = name !== "coach";
    if (name === "today") openToday();
    if (name === "plan") Plan.open();
    if (name === "training") { Training.open(testDay || Race.todayInSingapore()); Runs.open(); }
    if (name === "coach") Coach.open(testDay || Race.todayInSingapore());
    if (name === "more") { More.open(); Training.openProblems(); }
    Log.shut();
    if (log) Log.open(name, testDay || Race.todayInSingapore());
    scrollTo(0, 0);
  }

  const openToday = () => Today.open(testDay || Race.todayInSingapore(), !testDay);
  addEventListener("hashchange", show);
  addEventListener("storage", () => { if (!$("today").hidden) openToday(); }); // another window saved something
  // The light under the finger on glass buttons (from SG Transit); the empty touch listener lets iOS show :active.
  document.addEventListener("pointerdown", (e) => {
    const el = e.target.closest?.(".glass");
    if (!el) return;
    const box = el.getBoundingClientRect();
    el.style.setProperty("--px", `${e.clientX - box.left}px`);
    el.style.setProperty("--py", `${e.clientY - box.top}px`);
  });
  document.addEventListener("touchstart", () => {}, { passive: true });
  // A page left open on a phone must move on to the new day.
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) return;
    draw();
    if (!$("today").hidden) openToday();
    if (!$("training").hidden) Training.open(testDay || Race.todayInSingapore()); // the calendar's "today" moves too
    if (!$("log").hidden) Log.open(location.hash === "#log" ? toLog.hash.slice(1) : location.hash.slice(1), testDay || Race.todayInSingapore());
  });
  // a new day while the page stays open
  setInterval(() => { const was = drawn; draw(); if (was !== drawn && !$("today").hidden) openToday(); }, 60000);
  draw();
  show();
})();
