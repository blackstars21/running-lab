"""Look shared by every page."""
import streamlit as st

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@500;600;700&family=IBM+Plex+Sans:wght@400;500;600&display=swap');
:root { --bg:#0F1316; --surface:#171C21; --raise:#1E252B; --line:rgba(236,234,228,.10); --chalk:#ECEAE4;
  --steel:#8D98A3; --dim:#B4BCC4; --display:'Barlow Condensed','Arial Narrow',sans-serif;
  --ok:#6FD39A; --warn:#F2B84B; --bad:#F0624D; --info:#5BB5E8; --r-sm:8px; --r-md:12px; --r-lg:16px; }
html, body, .stApp, :where(.stApp) :where(p, label, li, input, textarea, button, small, div, span) {
  font-family: 'IBM Plex Sans', system-ui, -apple-system, sans-serif; }
.stApp [data-testid="stIconMaterial"], .stApp [class*="material"] { font-family: 'Material Symbols Rounded' !important; }
header[data-testid="stHeader"] { background: transparent; pointer-events: none; }
header[data-testid="stHeader"] :is(button, a) { pointer-events: auto; }
.stAppDeployButton, [data-testid="stStatusWidget"] { display: none; }
.block-container { padding: 1.25rem 1rem 6.5rem 1rem; max-width: 760px; }
:focus-visible { outline: 2px solid var(--chalk) !important; outline-offset: 2px; }

/* ---- type ---- */
[data-testid="stMetricValue"], [data-testid="stMetricValue"] * { font-family: var(--display) !important; font-weight: 600; letter-spacing: .01em; font-variant-numeric: tabular-nums; }
[data-testid="stMetricLabel"] p { font-size: .8rem; color: var(--steel); }
[data-testid="stWidgetLabel"] p, .stSlider label p { font-size: .84rem; color: var(--dim); }
[data-testid="stCaptionContainer"] { color: var(--steel); line-height: 1.5; opacity: 1; max-width: 75ch; }
.stApp :is(h1, h2, h3, h4), .stApp :is(h1, h2, h3, h4) * { font-family: var(--display) !important; letter-spacing: .02em; text-wrap: balance; }
.stApp h2 { font-size: 1.6rem; }
.stApp h3 { font-size: 1.3rem; }
.stApp h4 { font-size: 1.2rem; }
::selection { background: rgba(91,181,232,.38); }
[data-testid="stExpander"] details { border: 1px solid var(--line); border-radius: 10px; background: var(--surface); }
[data-testid="stExpander"] summary p { font-weight: 500; font-size: .92rem; }
div[data-testid="stFileUploader"] section { padding: .7rem; border-radius: 10px; background: var(--surface); }
[data-testid^="stBaseButton-primary"], [data-testid^="stBaseButton-primary"] p { color: var(--bg) !important; font-weight: 600; }
[data-testid^="stBaseButton-primary"]:disabled { opacity: .45; }
.stButton button, .stDownloadButton button { border-radius: 10px; font-weight: 500; min-height: 2.75rem; }
[data-testid="stSlider"] { padding-top: .1rem; }
[data-baseweb="slider"] div[role="slider"] { width: 22px; height: 22px; }
[data-testid="stSegmentedControl"] button, [data-testid="stPills"] button { min-height: 2.5rem; }
[data-testid="stElementContainer"]:has([data-testid="stButtonGroup"]) { width: 100% !important; }
[data-testid="stButtonGroup"], [data-testid="stButtonGroup"] > div { width: 100%; max-width: none !important; }
[data-testid="stButtonGroup"] button[aria-checked="true"], [data-testid="stButtonGroup"] button[aria-pressed="true"] { background: var(--chalk) !important; border-color: var(--chalk) !important; }
[data-testid="stButtonGroup"] button[aria-checked="true"] *, [data-testid="stButtonGroup"] button[aria-pressed="true"] * { color: var(--bg) !important; font-weight: 600; }
[data-testid="stButtonGroup"] [role="radiogroup"] { width: 100%; flex-wrap: nowrap; }
[data-testid="stButtonGroup"] button { flex: 1 1 auto; min-width: 0; justify-content: center; white-space: nowrap; }
[class*="st-key-zone_pill"] [data-testid="stButtonGroup"] > div, [class*="st-key-zone_pill"] [role="radiogroup"], [class*="st-key-zone_pill"] [role="group"] {
  flex-wrap: nowrap !important; overflow-x: auto; scrollbar-width: none; gap: .4rem; }
[class*="st-key-zone_pill"] button { flex: 0 0 auto; }
[data-testid="stButtonGroup"] button { min-height: 2.6rem; }
/* 0 to 10 tap chips: two rows of thumb-sized squares */
[class*="st-key-score_"] [data-testid="stButtonGroup"] :is([role="radiogroup"], [role="group"]), [class*="st-key-score_"] [data-testid="stButtonGroup"]:not(:has([role="radiogroup"], [role="group"])) {
  display: grid !important; grid-template-columns: repeat(6, 1fr); gap: .4rem; }
[class*="st-key-score_"] button { min-height: 2.75rem; }

/* ---- header ---- */
.stApp .app-title { font-family: var(--display) !important; font-size: 1.55rem !important; font-weight: 700; letter-spacing: .01em; margin: 0; line-height: 1; white-space: nowrap; }
.app-title .pulse { display:inline-block; width: 26px; height: 18px; margin-right: 8px; vertical-align: -1px; color: var(--bad); }
.app-title .pulse svg { width:100%; height:100%; display:block; }
[data-testid="stMarkdownContainer"]:has(.app-sub), [data-testid="stMarkdownContainer"]:has(.app-title) { margin-bottom: 0; }
.st-key-modes { margin: .1rem 0 .2rem; }
.st-key-modes label p { font-size: .8rem; }
.app-sub { font-size: .76rem; color: var(--steel); margin: 0; line-height: 1.35; }
.sync-dot { display:inline-block; width:7px; height:7px; border-radius:50%; margin-right:6px; vertical-align: middle; }

/* keep marked column rows side by side on phones */
div[data-testid="stHorizontalBlock"]:has(.keep-row), div[data-testid="stHorizontalBlock"]:has([data-testid="stNumberInput"]) { flex-wrap: nowrap !important; gap: .6rem !important; }
div[data-testid="stHorizontalBlock"]:has(.keep-row) > div[data-testid="stColumn"], div[data-testid="stHorizontalBlock"]:has([data-testid="stNumberInput"]) > div[data-testid="stColumn"] { min-width: 0 !important; flex: 1 1 0 !important; }
div[data-testid="stHorizontalBlock"]:has([data-testid="stMetric"]) { flex-wrap: nowrap !important; gap: .5rem !important; }
div[data-testid="stHorizontalBlock"]:has([data-testid="stMetric"]) > div[data-testid="stColumn"] { min-width: 0 !important; flex: 1 1 0 !important; }
[data-testid="stMetricValue"] { font-size: 1.55rem !important; white-space: normal; }
[data-testid="stMetricLabel"] p { white-space: normal; line-height: 1.25; }
.keep-row { display:none; }
/* rehab log: sets and reps stay on one line, for quick entry on a phone */
div[data-testid="stHorizontalBlock"]:has(input[aria-label="Sets"]) { flex-wrap: nowrap !important; gap: .6rem !important; }
div[data-testid="stHorizontalBlock"]:has(input[aria-label="Sets"]) > div[data-testid="stColumn"] { min-width: 0 !important; flex: 1 1 0 !important; }

/* ---- tabs: thumb-reach bar at the bottom ---- */
div[data-testid="stTabs"] [role="tablist"] { position: fixed; left: 0; right: 0; bottom: 0; z-index: 999;
  background: rgba(15,19,22,.94); backdrop-filter: blur(10px); border-top: 1px solid var(--line);
  padding: 0 max(.5rem, calc((100vw - 760px) / 2 + .5rem)) env(safe-area-inset-bottom); gap: 0; justify-content: space-between; }
/* phones: Streamlit's floating "Manage app" button sits bottom-right, so keep the tabs clear of that corner */
@media (max-width: 640px) {
  div[data-testid="stTabs"] [role="tablist"] { padding-right: 4.4rem; }
  div[data-testid="stTabs"] [role="tablist"] [role="tab"] p { font-size: .95rem !important; letter-spacing: 0; }
}
div[data-testid="stTabs"] [role="tab"] { flex: 1 1 0; justify-content: center; height: 3.3rem; padding: 0; }
div[data-testid="stTabs"] [role="tab"] p { font-family: var(--display) !important; font-size: 1.15rem !important; font-weight: 600; letter-spacing: .03em; }
div[data-testid="stTabs"] .react-aria-SelectionIndicator { display: none; }
div[data-testid="stTabs"] [role="tab"][aria-selected="true"] { box-shadow: inset 0 3px 0 var(--chalk); }
div[data-testid="stTabs"] [role="tab"]:hover p { color: var(--chalk); }
div[data-testid="stTabs"] [data-baseweb="tab-panel"] { padding-top: .4rem; }
div[data-testid="stTabs"] [data-baseweb="tab-border"] { display: none; }
div[data-testid="stTabs"] [role="tab"][aria-selected="false"] p { color: var(--steel); }
[data-testid="stVerticalBlock"] { gap: .65rem; }
/* ---- race tab ---- */
.race-hero { --zc: #6FD39A; }
.rc-big { font-family: var(--display) !important; font-size: 5.2rem; font-weight: 600; color: var(--chalk); line-height: .95; font-variant-numeric: tabular-nums; }
.rc-unit { font-size: 1.05rem; color: var(--dim); }
.rc-goal { display:grid; grid-template-columns: repeat(2, 1fr); gap: 8px; margin-top: 14px; }
.rc-goal div { background: var(--raise); border-radius: 10px; padding: 8px 10px; }
.rc-goal span { display:block; font-size: .7rem; text-transform: uppercase; letter-spacing: .08em; color: var(--steel); }
.rc-goal b { font-family: var(--display) !important; font-size: 1.15rem; font-weight: 600; color: var(--chalk); white-space: nowrap; }
.rc-status { margin-top: 12px; font-size: .82rem; color: var(--dim); }
.rc-tag { display:inline-block; font-size: .7rem; text-transform: uppercase; letter-spacing: .07em; color: #F2B84B;
  border: 1px solid rgba(242,184,75,.45); border-radius: 99px; padding: 1px 8px; margin-left: 6px; vertical-align: middle; font-weight: 600; }
.rc-now { background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 12px 14px 8px; }
.rc-now-h { font-size: .82rem; color: var(--dim); margin-bottom: 8px; }
.rc-sess { display:flex; align-items:center; gap: 12px; border: 1px solid color-mix(in srgb, var(--rc) 45%, transparent); background: var(--raise);
  border-radius: 10px; padding: 10px 12px; margin-bottom: 8px; }
.rc-day { width: 4.6rem; font-size: .78rem; color: var(--steel); text-transform: uppercase; letter-spacing: .06em; flex: none; }
.rc-what { display:flex; justify-content: space-between; align-items: baseline; gap: 10px; flex: 1; flex-wrap: wrap; }
.rc-what b { font-size: .92rem; color: var(--chalk); font-weight: 600; }
.rc-what span { font-family: var(--display) !important; font-size: 1.25rem; font-weight: 600; color: var(--rc); }
.rc-how { background: var(--surface); border: 1px solid color-mix(in srgb, var(--rc) 45%, transparent); border-radius: 12px; padding: 12px 16px; margin-bottom: 10px; }
.rc-how-h { display:flex; justify-content: space-between; align-items: baseline; }
.rc-how-h b { font-family: var(--display) !important; font-size: 1.35rem; font-weight: 600; color: var(--rc); letter-spacing: .02em; }
.rc-how-h span { font-size: .76rem; color: var(--steel); }
.rc-how ul, .rc-rules { margin: 6px 0 0; padding-left: 1.1rem; color: var(--dim); font-size: .86rem; line-height: 1.6; }
.rc-rules li { margin-bottom: 6px; }
.rc-bars { display:flex; align-items: flex-end; gap: 4px; height: 150px; background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 12px 10px 8px; }
.rc-bar { flex: 1; height: 100%; display:flex; flex-direction: column; justify-content: flex-end; align-items: center; gap: 3px; min-width: 0; }
.rc-bar i { display:block; width: 100%; background: #6FD39A; border-radius: 3px 3px 0 0; }
.rc-bar i.easy { background: rgba(111,211,154,.4); }
.rc-bar i.race { background: #F2B84B; }
.rc-bar em { font-style: normal; font-size: .7rem; color: var(--dim); font-variant-numeric: tabular-nums; }
.rc-bar small { font-size: .68rem; color: var(--steel); }
.rc-bar.past { opacity: .45; }
.rc-bar.now small { color: var(--chalk); font-weight: 700; }
.rc-bar.now i { box-shadow: 0 0 0 2px var(--chalk); }
.rc-note { font-size: .74rem; color: var(--steel); margin: 6px 2px 0; }
.rc-week { display:flex; align-items: center; gap: 12px; flex-wrap: wrap; background: var(--surface); border: 1px solid var(--line);
  border-radius: 12px; padding: 10px 12px; margin-bottom: 6px; }
.rc-week.past { opacity: .5; }
.rc-week.now { background: var(--raise); border-color: #6FD39A; box-shadow: 0 0 0 1px #6FD39A; }
.rc-wk { width: 3.2rem; flex: none; }
.rc-wk b { display:block; font-family: var(--display) !important; font-size: 1.35rem; font-weight: 600; color: var(--chalk); line-height: 1.05; }
.rc-wk span { font-size: .72rem; color: var(--steel); }
.rc-body { display:grid; grid-template-columns: 1fr 1fr 1.6fr; gap: 8px; flex: 1; min-width: 0; font-size: .84rem; color: var(--chalk); }
.rc-body span { display:block; font-size: .7rem; text-transform: uppercase; letter-spacing: .07em; color: var(--steel); }
.rc-body b { color: #F2B84B; }
.rc-body .rc-tag { grid-column: 1 / -1; justify-self: start; margin: 0; }
.rc-split { display:grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
.rc-split div { background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 10px 12px; }
.rc-split span { display:block; font-size: .7rem; text-transform: uppercase; letter-spacing: .07em; color: var(--steel); }
.rc-split b { display:block; font-family: var(--display) !important; font-size: 1.5rem; font-weight: 600; color: var(--chalk); line-height: 1.2; }
.rc-split small { font-size: .72rem; color: var(--dim); line-height: 1.3; display:block; }

/* ---- hero readout ---- */
.hero { background: var(--surface); border: 1px solid color-mix(in srgb, var(--zc, var(--chalk)) 45%, transparent);
  border-radius: 14px; padding: 16px 18px 18px; margin: 10px 0 12px; }
.hero-zone { display:flex; align-items:center; gap:8px; font-size: .88rem; font-weight: 500; color: var(--dim); }
.hero-zone i { width: 10px; height: 10px; border-radius: 3px; background: var(--zc); display:inline-block; }
.hero-zone b { color: var(--chalk); font-weight: 600; }
.hero-row { display:flex; align-items: baseline; gap: 14px; flex-wrap: wrap; margin-top: 4px; }
.hero-value { font-family: var(--display) !important; font-size: 5.2rem; font-weight: 600; color: var(--chalk); line-height: .95; letter-spacing: -.01em; font-variant-numeric: tabular-nums; }
.hero-unit { font-size: 1.5rem; font-weight: 500; color: var(--steel); margin-left: 4px; letter-spacing: .01em; }
.hero-alt { font-family: var(--display) !important; font-size: 1.6rem; font-weight: 600; color: var(--zc, var(--chalk)); font-variant-numeric: tabular-nums; }
.hero-sub { font-size: .88rem; color: var(--dim); margin-top: 10px; line-height: 1.5; }
.hero-sub b { color: var(--chalk); font-weight: 600; font-variant-numeric: tabular-nums; }
.hero-chip { display:inline-block; padding: 3px 10px; border-radius: 6px; font-size: .78rem; font-weight: 500;
  background: var(--raise); color: var(--dim); margin: 10px 6px 0 0; }
.ribbon { position: relative; display:flex; gap: 3px; height: 8px; margin: 16px 0 6px; }
.ribbon span { flex: 1 1 0; border-radius: 2px; background: var(--c); opacity: .38; }
.ribbon span.on { opacity: 1; }
.ribbon .pin { position:absolute; top:-5px; width:3px; height:18px; margin-left:-1.5px; background: var(--chalk); border-radius: 2px; box-shadow: 0 0 0 2px var(--surface); }
.ribbon-lbl { display:flex; justify-content: space-between; font-size: .72rem; color: var(--steel); font-variant-numeric: tabular-nums; }

/* ---- today's run ---- */
.trun { margin: 0; }
.trun-what { font-family: var(--display) !important; font-size: 2.5rem; font-weight: 600; line-height: 1.05; color: var(--chalk); margin-top: 4px; }
.trun .rc-goal small { display:block; font-size: .74rem; color: var(--steel); line-height: 1.35; }
.trun .rc-goal b { white-space: normal; }

/* ---- run chart: one chart on wide screens, two stacked panels on phones ---- */
[class*="st-key-runchart_narrow"] { display: none; }
@media (max-width: 640px) { [class*="st-key-runchart_wide"] { display: none; } [class*="st-key-runchart_narrow"] { display: flex; } }

/* ---- notes ---- */
.conf { display:flex; gap:10px; align-items:flex-start; padding: 11px 14px; margin: 4px 0 6px; font-size: .84rem; line-height: 1.5;
  color: var(--dim); background: color-mix(in srgb, var(--cc, var(--steel)) 7%, transparent); border-radius: 10px;
  border: 1px solid color-mix(in srgb, var(--cc, var(--steel)) 32%, transparent); }
.conf .dot { flex: 0 0 auto; width: 9px; height: 9px; margin-top: 6px; border-radius: 50%; background: var(--cc, var(--steel));
  font-size: 0; overflow: hidden; }
.conf b { color: var(--chalk); font-weight: 600; }
.conf small { color: var(--steel); font-size: .78rem; }
.conf-high { --cc: #6FD39A; } .conf-med { --cc: #F2B84B; } .conf-low { --cc: #F0624D; }

/* ---- zone ladder ---- */
.zone { flex-wrap: wrap; display:flex; justify-content: space-between; align-items: center; gap: 12px; background: var(--surface);
  border: 1px solid var(--line); border-radius: 10px; padding: 10px 14px; margin-bottom: 6px; }
.zone.active { background: var(--raise); border-color: var(--zc); }
.zone-name { display:flex; align-items:center; gap: 8px; font-size: .92rem; font-weight: 600; color: var(--chalk); }
.zone-name::before { content: ""; flex: 0 0 auto; width: 10px; height: 10px; border-radius: 3px; background: var(--zc); }
.zone-desc { font-size: .76rem; color: var(--steel); margin-top: 1px; line-height: 1.35; padding-left: 18px; }
.zone > div:first-child { flex: 1 1 10rem; min-width: 0; }
.zone-right { text-align: right; flex: 0 0 auto; margin-left: auto; }
.zone-pace { white-space: nowrap; }
.zone-hr { max-width: 9.5rem; margin-left: auto; }
.zone-pace { font-family: var(--display) !important; font-size: 1.3rem; font-weight: 600; color: var(--chalk); font-variant-numeric: tabular-nums; letter-spacing: .01em; line-height: 1.15; }
.zone-hr { font-size: .74rem; color: var(--steel); font-variant-numeric: tabular-nums; }

.insight { background: var(--surface); border: 1px solid var(--line); border-radius: 10px;
  padding: 11px 14px; font-size: .88rem; color: var(--dim); margin: 4px 0 6px; line-height: 1.5; }
.insight b { color: var(--chalk); font-weight: 600; }
.section-h { font-family: var(--display) !important; font-size: 1.3rem; font-weight: 600; letter-spacing: .02em; color: var(--chalk); margin: 20px 0 8px; }
.empty { text-align:center; padding: 30px 18px; border: 1px dashed rgba(236,234,228,.22); border-radius: 12px; color: var(--steel); font-size: .9rem; line-height: 1.5; }
.empty b { color: var(--chalk); font-weight: 600; }

@media (max-width: 480px) {
  .hero-value { font-size: 4.6rem; }
  .block-container { padding-top: .9rem; }
}
@media (max-width: 560px) {
  /* the dashboard's seven long tab names don't fit across a phone: two rows of four */
  .block-container:has(.dash-title) div[data-testid="stTabs"] [role="tablist"] { flex-wrap: wrap; }
  .block-container:has(.dash-title) div[data-testid="stTabs"] [role="tab"] { flex: 1 0 25%; height: 2.9rem; }
  .block-container:has(.dash-title) div[data-testid="stTabs"] [role="tab"] p { font-size: .88rem !important; white-space: nowrap; }
  .block-container:has(.dash-title) { padding-bottom: 8.5rem; }
}
@media (prefers-reduced-motion: reduce) { * { transition: none !important; animation: none !important; } }

/* ---- touch: bigger +/- steppers and inputs, readable disabled buttons ---- */
@media (pointer: coarse), (max-width: 640px) {
  [data-testid="stNumberInput"] input { min-height: 3rem; font-size: 1.05rem; }
  [data-testid="stNumberInput"] button { min-width: 2.9rem; min-height: 3rem; }
  [data-testid="stCheckbox"] label, [data-testid="stToggle"] label { min-height: 2.6rem; align-items: center; }
  [data-testid="stSelectbox"] [data-baseweb="select"] > div { min-height: 3rem; }
}
[data-testid^="stBaseButton-primary"]:disabled, [data-testid^="stBaseButton-primary"]:disabled p { background: var(--raise) !important; color: var(--dim) !important; opacity: 1; border-color: var(--line); }

/* ---- v2 look ---- */
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p { font-size: .8rem !important; line-height: 1.45; max-width: 62ch; }
.section-h { display:flex; align-items:center; gap:10px; font-family: var(--display) !important; font-size: .95rem !important; font-weight: 600;
  text-transform: uppercase; letter-spacing: .14em !important; color: var(--steel) !important; margin: 28px 0 10px !important; }
.section-h::after { content:""; flex:1; height:1px; background: var(--line); }
.stApp h2, .stApp h3 { text-transform: none; }
[data-testid="stAlert"] { border-radius: var(--r-md); border: 1px solid rgba(236,234,228,.16); background: rgba(236,234,228,.05); color: var(--dim); }
[data-testid="stAlert"] p { font-size: .88rem; line-height: 1.5; }
[data-testid="stAlert"]:has([data-testid="stAlertContentError"]) { background: rgba(240,98,77,.08); border-color: rgba(240,98,77,.38); }
[data-testid="stAlert"]:has([data-testid="stAlertContentWarning"]) { background: rgba(242,184,75,.08); border-color: rgba(242,184,75,.38); }
[data-testid="stAlert"]:has([data-testid="stAlertContentSuccess"]) { background: rgba(111,211,154,.08); border-color: rgba(111,211,154,.38); }
[data-testid="stAlert"]:has([data-testid="stAlertContentInfo"]) { background: rgba(91,181,232,.08); border-color: rgba(91,181,232,.38); }
[data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid="stVerticalBlock"]) { border-radius: var(--r-lg); }
[data-testid="stForm"], div[data-testid="stVerticalBlockBorderWrapper"][class*="st-emotion"] { border-radius: var(--r-lg); border-color: var(--line); }
[data-testid="stTextInput"] input, [data-testid="stNumberInput"] input, [data-testid="stSelectbox"] [data-baseweb="select"] > div, textarea {
  border-radius: 10px !important; }
.stApp [data-baseweb="slider"] > div > div:first-child { background: rgba(236,234,228,.14); }
.stApp [data-baseweb="slider"] div[role="slider"] { background: var(--chalk); box-shadow: 0 0 0 4px rgba(236,234,228,.14); }
.app-sub { display:flex; flex-wrap:wrap; gap:6px; margin-top: 8px; }
.pill { display:inline-flex; align-items:center; gap:6px; font-size:.74rem; color: var(--dim); background: var(--surface);
  border: 1px solid var(--line); border-radius: 99px; padding: 3px 10px; }

/* today: status card and pointer rows */
.mstat { display:flex; align-items:center; gap:12px; background: var(--surface); border:1px solid var(--line); border-radius: var(--r-md); padding: 12px 14px; }
.mstat .dot { flex:none; width:10px; height:10px; border-radius:50%; background: var(--warn); box-shadow: 0 0 0 4px rgba(242,184,75,.16); }
[data-testid="stElementContainer"]:has(.mstat) + [data-testid="stElementContainer"] { margin-top: .9rem; } /* its button sits clear of it */
.mstat.done .dot { background: var(--ok); box-shadow: 0 0 0 4px rgba(111,211,154,.16); }
.mstat p { margin:0; font-size:.9rem; color: var(--dim); line-height:1.45; }
.ptr { display:grid; grid-template-columns: 4.6rem 1fr; gap: 12px; align-items: baseline; background: var(--surface);
  border:1px solid var(--line); border-left: 3px solid var(--tc, var(--steel)); border-radius: var(--r-md); padding: 11px 14px; margin-bottom: 8px; }
.ptr .tag { font-size:.7rem; font-weight:600; text-transform:uppercase; letter-spacing:.1em; color: var(--tc, var(--steel)); }
.ptr .txt { font-size:.9rem; line-height:1.5; color: var(--chalk); }
.ptr.muted { border-left-color: var(--line); } .ptr.muted .txt { color: var(--dim); }
.t-run { --tc: var(--info); } .t-lift { --tc: #B58CF0; } .t-pain { --tc: var(--bad); } .t-plan { --tc: var(--ok); }
.t-rest { --tc: var(--warn); } .t-data { --tc: var(--steel); }

/* bottom bar v2: icon over label, short active marker */
div[data-testid="stTabs"] [role="tab"] { flex-direction: column; gap: 1px; height: 3.7rem; justify-content: center; position: relative; }
div[data-testid="stTabs"] [role="tab"] > div, div[data-testid="stTabs"] [role="tab"] [data-testid="stMarkdownContainer"] { display:flex; flex-direction:column; align-items:center; gap:1px; }
div[data-testid="stTabs"] [role="tab"] p { text-align:center; line-height: 1.15; margin:0; }
div[data-testid="stTabs"] [role="tab"] p span[role="img"] { display:block !important; font-size: 1.35rem !important; line-height: 1.1; margin: 0 auto 2px; vertical-align: baseline; }
[data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapsedControl"] { display:none !important; }
div[data-testid="stTabs"] [role="tab"] p { font-size: .72rem !important; font-family: 'IBM Plex Sans', sans-serif !important; letter-spacing: .01em !important; font-weight: 500; white-space: nowrap; }
div[data-testid="stTabs"] [role="tab"][aria-selected="true"] { box-shadow: none; }
div[data-testid="stTabs"] [role="tab"][aria-selected="true"]::before { content:""; position:absolute; top:0; left:50%; width:26px; height:3px; margin-left:-13px; border-radius:0 0 3px 3px; background: var(--chalk); }
div[data-testid="stTabs"] [role="tab"][aria-selected="true"] p { color: var(--chalk) !important; }
@media (max-width: 640px) { div[data-testid="stTabs"] [role="tab"] p { font-size: .66rem !important; letter-spacing: -.01em !important; } div[data-testid="stTabs"] [role="tab"] { min-width: 0; } }
[data-testid="stTabsScrollLeft"], [data-testid="stTabsScrollRight"] { display:none !important; }
.block-container:has(.dash-title) div[data-testid="stTabs"] [role="tab"] { height: 2.9rem; }

@media (prefers-reduced-motion: no-preference) {
  @keyframes rise { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
  .ptr, .hero, .zone, .mstat, .rc-sess, .rc-week, .insight { animation: rise .18s ease-out both; }
  .stButton button, .stDownloadButton button { transition: background-color .12s, transform .12s, border-color .12s; }
  .stButton button:active { transform: scale(.98); }
}
</style>
"""


PULSE_SVG = ('<svg viewBox="0 0 26 18" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" '
             'stroke-linejoin="round" aria-hidden="true"><path d="M1 10h5l2.5-7 4 13 3-9 1.5 3H25"/></svg>')


def style() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def title(text: str, extra: str = "") -> None:
    st.markdown(f'<p class="app-title {extra}"><span class="pulse">{PULSE_SVG}</span>{text}</p>', unsafe_allow_html=True)
