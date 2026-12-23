"""HTML report of the run: <output>/<run>/report.html.

One self-contained file (no internet access needed). A header with the status of the
run; the run overview with one card per peril (status, STEC, AEP / OEP 200, mean annual
loss and a small AEP curve of the catfile); then one section per peril with its key
figures and four tabs: Results (AEP / OEP of the catfile against the full simulation,
values at the return periods of the R Result Report), Calibration (OEP of every fitted
law against the scenarios, one card per LoB), Backtests (simulated value and 95 % band
against each target, correlation, downsizing) and Inputs; the model limitations and the
run settings. A run with the perils of several entities is shown by entity (overview,
navigation, order of the sections); a run of one entity is shown without grouping. The
content is the JSON of multiline.report, embedded in the page and drawn by a small script: interactive charts (crosshair and tooltip, also with the keyboard),
every value also in a table, light and dark mode, a print layout with every tab shown.
"""

import json
from pathlib import Path


def _json(data):
    """JSON safe inside a <script> element."""
    return (json.dumps(data, allow_nan=False, separators=(",", ":"))
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


def write_html_report(path, run_report):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    title = run_report["title"]
    html = (TEMPLATE.replace("__TITLE__", title.replace("<", "&lt;"))
            .replace("__DATA__", _json(run_report)))
    path.write_text(html, encoding="utf-8")
    return path


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root {
  color-scheme: light;
  --page: #f4f5f8; --surface: #ffffff; --surface-2: #f8f9fb; --ink: #16192b; --ink-2: #5f6478; --ink-3: #8a8fa3;
  --grid: #e8eaf0; --axis: #c4c8d4; --ring: rgba(22,25,43,0.09); --brand: #2f3e6b; --brand-2: #1d2747;
  --brand-soft: #eef1f8; --brand-ink: #ffffff;
  --s1: #257de0; --s2: #f47230; --s3: #00b894; --s4: #f2a600; --s5: #ee7fac; --s6: #008a17;
  --good: #0aac23; --warning: #fbb315; --critical: #dc3c3d; --good-text: #006c10; --warning-text: #8a5a00;
  --good-soft: #e9f8ec; --warning-soft: #fff6e0; --critical-soft: #fdecec; --total: #2f3e6b;
  --shadow: 0 1px 2px rgba(22,25,43,.04), 0 6px 20px rgba(22,25,43,.05);
}
@media (prefers-color-scheme: dark) {
  :root {
    color-scheme: dark;
    --page: #0d0f16; --surface: #171a24; --surface-2: #1d2130; --ink: #eceef4; --ink-2: #a2a7b8; --ink-3: #757b8f;
    --grid: #2a2e3d; --axis: #444a5e; --ring: rgba(255,255,255,0.09); --brand: #2f3e6b; --brand-2: #1a223d;
    --brand-soft: #222a44;
    --s1: #338ced; --s2: #e76624; --s3: #00a888; --s4: #d28e05; --s5: #e24d8b; --s6: #0aac23;
    --good-text: #53c556; --warning-text: #f5c451;
    --good-soft: rgba(10,172,35,.14); --warning-soft: rgba(251,179,21,.14); --critical-soft: rgba(220,60,61,.16); --total: #8b9bd3;
    --shadow: 0 1px 2px rgba(0,0,0,.3);
  }
}
* { box-sizing: border-box; }
html { scroll-behavior: smooth; scroll-padding-top: 16px; }
body { margin: 0; background: var(--page); color: var(--ink);
       font: 14px/1.5 "Segoe UI", system-ui, -apple-system, sans-serif; -webkit-font-smoothing: antialiased; }
a { color: var(--s1); text-decoration: none; }
a:hover { text-decoration: underline; }

/* ---------- hero header */
header.top { background: radial-gradient(1200px 300px at 85% -40%, #4a5f9e 0%, transparent 60%),
                         linear-gradient(120deg, var(--brand-2), var(--brand));
             color: var(--brand-ink); padding: 30px 36px 26px; }
header.top .kicker { text-transform: uppercase; letter-spacing: .12em; font-size: 11px; opacity: .7; font-weight: 600; }
header.top h1 { margin: 4px 0 6px; font-size: 28px; font-weight: 650; letter-spacing: -.01em; }
header.top .meta { opacity: .8; font-size: 13px; display: flex; gap: 18px; flex-wrap: wrap; }
header.top .pills { display: flex; gap: 8px; margin-top: 16px; flex-wrap: wrap; }
.pill { display: inline-flex; gap: 6px; align-items: center; padding: 4px 12px; border-radius: 999px; font-size: 12.5px;
        font-weight: 600; background: rgba(255,255,255,.12); border: 1px solid rgba(255,255,255,.18); }
.pill .icon { font-size: 12px; }
.pill .icon.OK { color: #6fe07f; } .pill .icon.WARNING { color: #ffd166; } .pill .icon.ERROR { color: #ff8a8a; }

/* ---------- layout + nav */
.layout { display: flex; align-items: flex-start; max-width: 1560px; margin: 0 auto; }
nav { position: sticky; top: 0; width: 210px; flex: none; max-height: 100vh; overflow: auto; padding: 22px 10px 22px 16px; }
nav a { display: flex; gap: 8px; align-items: center; padding: 6px 10px; border-radius: 8px; color: var(--ink-2);
        text-decoration: none; font-size: 13.5px; border-left: 3px solid transparent; }
nav a:hover { background: var(--ring); color: var(--ink); text-decoration: none; }
nav a.active { background: var(--surface); color: var(--ink); font-weight: 600; border-left-color: var(--brand);
               box-shadow: var(--shadow); }
nav .group { margin: 18px 10px 6px; color: var(--ink-3); font-size: 11px; font-weight: 600; letter-spacing: .08em;
             text-transform: uppercase; }
main { flex: 1; min-width: 0; padding: 22px 28px 64px 12px; }

/* ---------- cards & headings */
section.card { background: var(--surface); border: 1px solid var(--ring); border-radius: 16px; padding: 24px 28px;
               margin: 0 0 24px; box-shadow: var(--shadow); }
h2 { margin: 0; font-size: 22px; font-weight: 650; letter-spacing: -.01em; display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
h3 { margin: 26px 0 10px; font-size: 12px; font-weight: 650; color: var(--ink-3); text-transform: uppercase; letter-spacing: .08em; }
h4 { margin: 18px 0 8px; font-size: 14px; font-weight: 600; }
.sub { color: var(--ink-2); margin: 4px 0 0; }
.note { color: var(--ink-3); font-size: 12px; margin-top: 6px; }

/* ---------- tiles */
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 12px; margin: 18px 0 8px; }
.tile { background: var(--surface-2); border: 1px solid var(--ring); border-radius: 12px; padding: 12px 16px; }
.tile .label { color: var(--ink-2); font-size: 12px; font-weight: 600; }
.tile .value { font-size: 24px; font-weight: 650; font-variant-numeric: tabular-nums; letter-spacing: -.01em; }
.tile .unit { color: var(--ink-3); font-size: 12px; }
.tile.hero { background: var(--brand-soft); border-color: transparent; border-left: 4px solid var(--brand); }
.tile.hero .value { font-size: 34px; }
.tile.status { display: flex; gap: 12px; align-items: center; }
.tile.status .big { font-size: 22px; width: 40px; height: 40px; border-radius: 12px; display: grid; place-items: center; flex: none; }
.tile.status.OK .big { background: var(--good-soft); color: var(--good); }
.tile.status.WARNING .big { background: var(--warning-soft); color: var(--warning); }
.tile.status.ERROR .big { background: var(--critical-soft); color: var(--critical); }
.tile.status.ALL .big { background: var(--brand-soft); color: var(--brand); }

/* ---------- peril cards (overview) */
.pgrid { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 14px; margin: 20px 0 8px; }
.pcard { display: block; color: inherit; text-decoration: none; background: var(--surface); border: 1px solid var(--ring);
         border-radius: 14px; padding: 16px 18px 10px; transition: transform .15s ease, box-shadow .15s ease; position: relative; overflow: hidden; }
.pcard:hover { transform: translateY(-2px); box-shadow: 0 10px 28px rgba(22,25,43,.10); text-decoration: none; }
.pcard::before { content: ""; position: absolute; inset: 0 0 auto 0; height: 3px; background: var(--good); }
.pcard.WARNING::before { background: var(--warning); } .pcard.ERROR::before { background: var(--critical); }
.pcard .row1 { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.pcard .name { font-size: 16px; font-weight: 650; min-width: 0; overflow-wrap: anywhere; }
.pcard .row1 .badge { flex: none; }
.ehead { display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap; margin: 28px 0 0; padding-bottom: 8px;
         border-bottom: 1px solid var(--grid); }
.ehead b { font-size: 17px; font-weight: 650; }
.ehead span { color: var(--ink-3); font-size: 12.5px; }
.ehead + .pgrid { margin-top: 14px; }
.pcard .where { color: var(--ink-3); font-size: 12px; margin-top: 2px; }
.pcard .stec { margin-top: 12px; display: flex; align-items: baseline; gap: 6px; }
.pcard .stec b { font-size: 30px; font-weight: 650; letter-spacing: -.02em; font-variant-numeric: tabular-nums; }
.pcard .stec span { color: var(--ink-2); font-size: 12px; }
.pcard .kv { display: grid; grid-template-columns: repeat(3, 1fr); gap: 4px; margin-top: 8px; }
.pcard .kv div { font-size: 11px; color: var(--ink-3); }
.pcard .kv b { display: block; font-size: 13.5px; color: var(--ink); font-variant-numeric: tabular-nums; }
.pcard svg { margin-top: 8px; }
.pcard .empty { color: var(--ink-3); font-size: 12.5px; margin: 18px 0; }

/* ---------- badges & icons */
.badge { display: inline-flex; gap: 5px; align-items: center; font-size: 11.5px; font-weight: 650; padding: 2px 10px;
         border-radius: 999px; letter-spacing: .02em; }
.badge.OK { background: var(--good-soft); color: var(--good-text); }
.badge.WARNING { background: var(--warning-soft); color: var(--warning-text); }
.badge.ERROR { background: var(--critical-soft); color: var(--critical); }
.icon { font-weight: 700; }
.icon.OK, .icon.good { color: var(--good); }
.icon.WARNING, .icon.warning { color: var(--warning); }
.icon.ERROR, .icon.critical { color: var(--critical); }
.chip { display: inline-block; font-size: 10.5px; font-weight: 650; padding: 1px 7px; border-radius: 999px;
        background: var(--brand-soft); color: var(--brand); margin-left: 6px; vertical-align: 1px; }
@media (prefers-color-scheme: dark) { .chip { color: var(--ink); } }

/* ---------- tabs */
.tabs { display: flex; gap: 4px; margin: 22px 0 0; border-bottom: 1px solid var(--grid); }
.tabs button { font: inherit; font-weight: 600; font-size: 13.5px; color: var(--ink-2); background: none; border: 0;
               padding: 10px 14px; cursor: pointer; border-bottom: 2px solid transparent; margin-bottom: -1px; border-radius: 8px 8px 0 0; }
.tabs button:hover { color: var(--ink); background: var(--surface-2); }
.tabs button[aria-selected="true"] { color: var(--ink); border-bottom-color: var(--brand); }
@media (prefers-color-scheme: dark) { .tabs button[aria-selected="true"] { border-bottom-color: var(--s1); } }
.tabs button .count { color: var(--ink-3); font-weight: 500; margin-left: 4px; }
.panel { padding-top: 6px; }

/* ---------- tables */
table { border-collapse: collapse; margin: 6px 0 10px; font-size: 13px; width: 100%; }
th, td { padding: 7px 12px; border-bottom: 1px solid var(--grid); text-align: left; vertical-align: top; }
thead th { color: var(--ink-3); font-weight: 650; font-size: 11.5px; text-transform: uppercase; letter-spacing: .05em;
           position: sticky; top: 0; background: var(--surface); }
tbody tr:hover td { background: var(--surface-2); }
tr.hl td { background: var(--brand-soft); font-weight: 650; }
tr.hl:hover td { background: var(--brand-soft); }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.scroll { overflow-x: auto; }
.narrow { max-width: 760px; }

/* ---------- callouts */
.callout { display: flex; gap: 10px; padding: 12px 14px; border-radius: 10px; background: var(--warning-soft); margin: 16px 0 0; }
.callout.info { background: var(--surface-2); }
ul.issues { padding-left: 0; list-style: none; margin: 0; }
ul.issues li { margin: 2px 0; display: flex; gap: 10px; }
ul.issues .code { color: var(--ink-2); font-size: 12px; }

/* ---------- charts */
.filters { display: flex; gap: 10px; align-items: center; margin: 14px 0 4px; font-size: 13px; color: var(--ink-2); }
select { font: inherit; padding: 5px 10px; border-radius: 8px; border: 1px solid var(--axis); background: var(--surface); color: var(--ink); }
.charts { display: grid; grid-template-columns: repeat(auto-fit, minmax(420px, 1fr)); gap: 20px; }
.chart { position: relative; min-width: 0; }
.chart .ctitle { font-weight: 650; margin-bottom: 2px; }
.legend { display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: 12px; color: var(--ink-2); margin: 2px 0 6px; }
.legend > span { white-space: nowrap; }
.legend span.key { display: inline-block; width: 16px; height: 2px; vertical-align: middle; margin-right: 5px; border-radius: 2px; }
.legend span.dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; vertical-align: middle; margin-right: 5px; background: var(--ink); }
.legend span.band { display: inline-block; width: 18px; height: 8px; border-radius: 4px; vertical-align: middle; margin-right: 5px; background: var(--s1); opacity: .25; }
.legend span.sq { display: inline-block; width: 10px; height: 10px; border-radius: 2px; vertical-align: middle; margin-right: 5px; }
.legend span.tline { display: inline-block; width: 0; height: 12px; border-left: 2px dashed var(--ink-2); vertical-align: middle; margin-right: 6px; }
svg { display: block; width: 100%; height: auto; overflow: visible; }
svg text { fill: var(--ink-3); font-size: 11px; font-variant-numeric: tabular-nums; }
svg text.lbl { fill: var(--ink); font-size: 12px; }
svg text.mark { fill: var(--ink-2); font-size: 10.5px; font-weight: 600; }
svg text.val { fill: var(--ink); font-size: 11px; font-weight: 600; }
svg text.sid { fill: var(--ink); font-size: 11px; font-weight: 650; }
svg:focus { outline: 2px solid var(--s1); outline-offset: 2px; }
svg g.brow:hover rect.hit { fill: var(--ring); }
.tip { position: absolute; pointer-events: none; background: var(--surface); border: 1px solid var(--ring);
       border-radius: 8px; padding: 7px 10px; font-size: 12px; box-shadow: 0 6px 18px rgba(0,0,0,.14); display: none;
       z-index: 5; white-space: nowrap; }
.tip .head { color: var(--ink-2); margin-bottom: 2px; }
.tip .row { display: flex; gap: 8px; align-items: center; }
.tip .row b { font-variant-numeric: tabular-nums; }
.tip .row span.key { width: 12px; height: 2px; display: inline-block; }
.tip .row .name { color: var(--ink-2); }
details { margin: 8px 0 12px; }
summary { cursor: pointer; color: var(--ink-2); font-size: 13px; font-weight: 600; }
summary:hover { color: var(--ink); }

/* ---------- calibration: one wide card per LoB, chart left, figures right */
.lob { border: 1px solid var(--ring); border-radius: 14px; padding: 18px 20px; margin: 14px 0;
       display: grid; grid-template-columns: minmax(0, 3fr) minmax(300px, 2fr); gap: 28px; }
.lob .lhead { grid-column: 1 / -1; display: flex; align-items: center; gap: 10px; margin-bottom: -14px; }
.lob .lhead b { font-size: 16px; }
@media (max-width: 1100px) { .lob { grid-template-columns: 1fr; } }

@media print {
  nav, .tabs, .filters { display: none; }
  .panel[hidden] { display: block !important; }
  section.card { break-inside: auto; box-shadow: none; }
  header.top { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
}
</style>
</head>
<body>
<header class="top"><div class="kicker">PS6 CAT Man-Made Multiline</div><h1 id="title"></h1><div class="meta" id="meta"></div><div class="pills" id="pills"></div></header>
<div class="layout"><nav id="nav"></nav><main id="main"></main></div>
<script id="report-data" type="application/json">__DATA__</script>
<script>
"use strict";
const R = JSON.parse(document.getElementById("report-data").textContent);
const TOTAL = "Total_Loss";
const ICON = {OK: "\u2714", WARNING: "\u26a0", ERROR: "\u2716"};
const LAW_COLOR = {"Lognormal": "--s1", "Weibull": "--s3", "Generalized Pareto": "--s4",
                   "Pareto Right Truncated": "--s5", "Custom": "--s1"};
const SIM_COLOR = "--s2", CATFILE_COLOR = "--s1", FULL_COLOR = "--s2";

// ---------------------------------------------------------------- DOM helpers (text only: no innerHTML)
function el(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (key === "class") node.className = value; else if (key === "text") node.textContent = value;
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) if (child != null) node.append(child instanceof Node ? child : String(child));
  return node;
}
function svgEl(tag, attrs) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs || {})) node.setAttribute(key, value);
  return node;
}
const nf0 = new Intl.NumberFormat("en-US", {maximumFractionDigits: 0});
const nf1 = new Intl.NumberFormat("en-US", {minimumFractionDigits: 1, maximumFractionDigits: 1});
function amount(v) { return v == null ? "-" : nf0.format(v); }
function millions(v) { return v == null ? "-" : nf1.format(v / 1e6); }
function pct(v) { return v == null ? "-" : (v >= 0 ? "+" : "") + (100 * v).toFixed(1) + "%"; }
function num(v, d) { return v == null ? "-" : Number(v).toLocaleString("en-US", {maximumFractionDigits: d ?? 4}); }
function param(v) {   // law parameters: 7 significant digits, scientific notation for small values
  if (v == null) return "-";
  const a = Math.abs(v);
  return a !== 0 && (a < 0.01 || a >= 1e15) ? Number(v).toExponential(6) : Number(Number(v).toPrecision(7)).toLocaleString("en-US", {maximumFractionDigits: 10});
}
function short(v) {
  if (v == null) return "-";
  const a = Math.abs(v);
  if (a >= 1e9) return (v / 1e9).toPrecision(3) + " bn";
  if (a >= 1e6) return (v / 1e6).toPrecision(3) + " M";
  if (a >= 1e3) return (v / 1e3).toPrecision(3) + " k";
  return String(Math.round(v));
}
function badge(status) {
  return el("span", {class: "badge " + status}, el("span", {text: ICON[status] || ""}), status);
}
function table(headers, rows, numeric, rowClass) {
  numeric = numeric || headers.map((_, i) => i > 0);
  const head = el("tr", {}, headers.map((h, i) => el("th", {class: numeric[i] ? "num" : "", text: h})));
  const body = rows.map((row, n) => el("tr", {class: rowClass ? rowClass(row, n) : ""}, row.map((cell, i) =>
    cell instanceof Node ? el("td", {class: numeric[i] ? "num" : ""}, cell)
                         : el("td", {class: numeric[i] ? "num" : "", text: cell == null ? "-" : String(cell)}))));
  return el("div", {class: "scroll"}, el("table", {}, el("thead", {}, head), el("tbody", {}, body)));
}
function tile(label, value, unit) {
  return el("div", {class: "tile"}, el("div", {class: "label", text: label}),
            el("div", {class: "value", text: value}), el("div", {class: "unit", text: unit}));
}
function issueList(issues) {
  return el("ul", {class: "issues"}, issues.map(issue => el("li", {},
    el("span", {class: "icon " + issue.severity, text: ICON[issue.severity] || ""}),
    el("div", {}, el("div", {}, [issue.file, issue.location].filter(Boolean).join(" - ") +
                       (issue.file || issue.location ? ": " : "") + issue.message),
       el("div", {class: "code", text: issue.code + (issue.hint ? " - " + issue.hint : "")})))));
}

// ---------------------------------------------------------------- line chart, log return period axis
// series: [{name, color (css var), points: [[x, y], ...], width, marker (true = points only)}]
function lineChart(opts) {
  const W = 640, H = 300, M = {l: 64, r: opts.endLabels ? 110 : 16, t: 10, b: 38};
  const wrap = el("div", {class: "chart"});
  if (opts.title) wrap.append(el("div", {class: "ctitle", text: opts.title}));
  const legend = el("div", {class: "legend"});
  for (const s of opts.series) {
    legend.append(el("span", {}, s.marker ? el("span", {class: "dot"})
                     : el("span", {class: "key", style: `background: var(${s.color}); height: ${s.width || 2}px`}),
                     s.name));
  }
  if (opts.series.length > 1) wrap.append(legend);
  const all = opts.series.flatMap(s => s.points.filter(p => p[1] != null && p[0] > 0));
  if (!all.length) { wrap.append(el("div", {class: "note", text: "No data."})); return wrap; }
  const xmin = Math.min(...all.map(p => p[0])), xmax = Math.max(...all.map(p => p[0]));
  const ymaxRaw = Math.max(...all.map(p => p[1]), 0) || 1;
  const step = niceStep(ymaxRaw / 5), ymax = Math.ceil(ymaxRaw * 1.04 / step) * step;
  const lx0 = Math.log10(xmin), lx1 = Math.log10(xmax);
  const X = x => M.l + (Math.log10(x) - lx0) / ((lx1 - lx0) || 1) * (W - M.l - M.r);
  const Y = y => H - M.b - y / ymax * (H - M.t - M.b);
  const svg = svgEl("svg", {viewBox: `0 0 ${W} ${H}`, tabindex: 0, role: "img",
                            "aria-label": (opts.title || "chart") + ". Values in the table below."});
  for (let y = 0; y <= ymax + 1e-9; y += step) {
    svg.append(svgEl("line", {x1: M.l, x2: W - M.r, y1: Y(y), y2: Y(y),
                              style: `stroke: var(${y === 0 ? "--axis" : "--grid"}); stroke-width: 1`}));
    const t = svgEl("text", {x: M.l - 6, y: Y(y) + 4, "text-anchor": "end"}); t.textContent = short(y); svg.append(t);
  }
  for (const x of [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000]) {
    if (x < xmin * 0.999 || x > xmax * 1.001) continue;
    svg.append(svgEl("line", {x1: X(x), x2: X(x), y1: M.t, y2: H - M.b, style: "stroke: var(--grid); stroke-width: 1"}));
    const t = svgEl("text", {x: X(x), y: H - M.b + 15, "text-anchor": "middle"}); t.textContent = x; svg.append(t);
  }
  const xt = svgEl("text", {x: (M.l + W - M.r) / 2, y: H - 4, "text-anchor": "middle"});
  xt.textContent = "Return period (years, log scale)"; svg.append(xt);
  if (opts.yLabel) {
    const yt = svgEl("text", {x: 12, y: (M.t + H - M.b) / 2, "text-anchor": "middle",
                              transform: `rotate(-90 12 ${(M.t + H - M.b) / 2})`});
    yt.textContent = opts.yLabel; svg.append(yt);
  }
  for (const m of opts.marks || []) {
    if (m < xmin || m > xmax) continue;
    svg.append(svgEl("line", {x1: X(m), x2: X(m), y1: M.t, y2: H - M.b, style: "stroke: var(--ink-3); stroke-dasharray: 3 4"}));
    const mt = svgEl("text", {x: X(m) + 5, y: M.t + 10, class: "mark"}); mt.textContent = "RP " + m; svg.append(mt);
  }
  const ends = [];
  for (const s of opts.series) {
    if (s.marker) {
      for (const [x, y] of s.points) {
        if (y == null) continue;
        svg.append(svgEl("circle", {cx: X(x), cy: Y(y), r: 5, style: "fill: var(--ink); stroke: var(--surface); stroke-width: 2"}));
      }
      continue;
    }
    let d = "", pen = false;
    for (const [x, y] of s.points) {
      if (y == null || x <= 0) { pen = false; continue; }
      d += (pen ? "L" : "M") + X(x).toFixed(1) + " " + Y(y).toFixed(1); pen = true;
    }
    svg.append(svgEl("path", {d, style: `fill: none; stroke: var(${s.color}); stroke-width: ${s.width || 2}; stroke-linejoin: round; opacity: ${s.opacity ?? 1}`}));
    const last = [...s.points].reverse().find(p => p[1] != null);
    if (last && opts.endLabels) ends.push({y: Y(last[1]), name: s.name});
  }
  ends.sort((a, b) => a.y - b.y);
  for (let i = 1; i < ends.length; i++) ends[i].y = Math.max(ends[i].y, ends[i - 1].y + 13);
  for (const e of ends) {
    const t = svgEl("text", {x: W - M.r + 6, y: e.y + 4}); t.textContent = e.name; svg.append(t);
  }
  // crosshair + tooltip (pointer and keyboard)
  const xs = [...new Set(all.map(p => p[0]))].sort((a, b) => a - b);
  const cross = svgEl("line", {y1: M.t, y2: H - M.b, style: "stroke: var(--ink-2); stroke-width: 1; display: none"});
  svg.append(cross);
  const tip = el("div", {class: "tip"});
  let current = -1;
  function nearest(series, x) {
    let best = null, gap = Infinity;
    for (const p of series.points) {
      if (p[1] == null || p[0] <= 0) continue;
      const g = Math.abs(Math.log10(p[0]) - Math.log10(x));
      if (g < gap) { gap = g; best = p; }
    }
    return best && gap < 0.02 ? best : null;
  }
  function show(index) {
    current = Math.max(0, Math.min(xs.length - 1, index));
    const x = xs[current], px = X(x);
    cross.setAttribute("x1", px); cross.setAttribute("x2", px); cross.style.display = "";
    tip.replaceChildren(el("div", {class: "head", text: "Return period " + num(x, 1) + " years"}));
    for (const s of opts.series) {
      const p = nearest(s, x);
      if (!p) continue;
      tip.append(el("div", {class: "row"},
        s.marker ? el("span", {class: "dot", style: "width:8px;height:8px;border-radius:50%;background:var(--ink)"})
                 : el("span", {class: "key", style: `background: var(${s.color})`}),
        el("b", {text: amount(p[1])}), el("span", {class: "name", text: s.name})));
    }
    tip.style.display = "block";
    const box = svg.getBoundingClientRect(), scale = box.width / W;
    const left = px * scale + 12, width = tip.offsetWidth;
    tip.style.left = (left + width > box.width ? px * scale - width - 12 : left) + "px";
    tip.style.top = (svg.offsetTop + M.t * scale) + "px";
  }
  function hide() { cross.style.display = "none"; tip.style.display = "none"; }
  svg.addEventListener("pointermove", ev => {
    const box = svg.getBoundingClientRect(), px = (ev.clientX - box.left) * W / box.width;
    const lx = lx0 + (px - M.l) / (W - M.l - M.r) * (lx1 - lx0);
    let best = 0, gap = Infinity;
    xs.forEach((x, i) => { const g = Math.abs(Math.log10(x) - lx); if (g < gap) { gap = g; best = i; } });
    show(best);
  });
  svg.addEventListener("pointerleave", hide);
  svg.addEventListener("blur", hide);
  svg.addEventListener("focus", () => show(current < 0 ? xs.findIndex(x => x >= 200) : current));
  svg.addEventListener("keydown", ev => {
    if (ev.key === "ArrowRight") { show(current + 1); ev.preventDefault(); }
    if (ev.key === "ArrowLeft") { show(current - 1); ev.preventDefault(); }
  });
  wrap.append(svg, tip);
  return wrap;
}
function niceStep(raw) {
  const p = Math.pow(10, Math.floor(Math.log10(raw))), f = raw / p;
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p;
}

// ---------------------------------------------------------------- overview cards, tabs, backtest chart
function sparkline(p) {
  const W = 300, H = 56;
  const c = p.curves && p.curves[TOTAL];
  if (!c) return null;
  const rps = p.chart_return_periods;
  const first = rps.findIndex((_, i) => (c.AEP_catfile[i] || 0) > 0);
  if (first < 0) return null;
  const pts = rps.map((rp, i) => [rp, c.AEP_catfile[i]]).slice(Math.max(0, first - 1)).filter(q => q[1] != null);
  const lx0 = Math.log10(pts[0][0]), lx1 = Math.log10(pts[pts.length - 1][0]);
  const ymax = Math.max(...pts.map(q => q[1])) || 1;
  const X = x => 2 + (Math.log10(x) - lx0) / (lx1 - lx0) * (W - 4), Y = y => H - 3 - y / ymax * (H - 8);
  const d = pts.map((q, i) => (i ? "L" : "M") + X(q[0]).toFixed(1) + " " + Y(q[1]).toFixed(1)).join("");
  const svg = svgEl("svg", {viewBox: `0 0 ${W} ${H}`, role: "img",
                            "aria-label": "AEP curve of the catfile, total, from RP " + num(pts[0][0], 1) + " to " + num(pts[pts.length - 1][0], 0)});
  svg.append(svgEl("path", {d: d + `L${X(pts[pts.length - 1][0])} ${H - 3}L${X(pts[0][0])} ${H - 3}Z`,
                            style: "fill: var(--s1); opacity: .10"}));
  svg.append(svgEl("path", {d, style: "fill: none; stroke: var(--s1); stroke-width: 2; stroke-linejoin: round"}));
  const at = pts.find(q => q[0] >= 200);
  if (at) {
    svg.append(svgEl("line", {x1: X(at[0]), x2: X(at[0]), y1: 4, y2: H - 3, style: "stroke: var(--axis); stroke-dasharray: 2 3"}));
    svg.append(svgEl("circle", {cx: X(at[0]), cy: Y(at[1]), r: 4, style: "fill: var(--s1); stroke: var(--surface); stroke-width: 2"}));
    const t = svgEl("text", {x: X(at[0]) - 6, y: 12, "text-anchor": "end", class: "mark"}); t.textContent = "RP 200"; svg.append(t);
  }
  return svg;
}

function perilCard(p, index) {
  const i = p.inputs || {}, k = p.key;
  const card = el("a", {class: "pcard " + p.status, href: "#peril-" + index},
    el("div", {class: "row1"}, el("span", {class: "name", text: shortName(p)}), badge(p.status)),
    el("div", {class: "where", text: [GROUPED ? null : i.entity, i.zone, i.currency_code].filter(Boolean).join(" \u00b7 ")}));
  if (!k) { card.append(el("div", {class: "empty", text: "Not simulated: see the checks."})); return card; }
  card.append(el("div", {class: "stec"}, el("b", {text: millions(k.stec)}), el("span", {text: "M " + i.currency_code + " STEC"})),
    el("div", {class: "kv"},
      el("div", {}, "AEP 200", el("b", {text: millions(k.aep_200)})),
      el("div", {}, "OEP 200", el("b", {text: millions(k.oep_200)})),
      el("div", {}, "Mean loss", el("b", {text: millions(k.mean)}))),
    sparkline(p));
  return card;
}

function statusTile(status, label, value, unit) {
  return el("div", {class: "tile status " + status},
    status === "ALL" ? null : el("div", {class: "big", text: ICON[status]}),
    el("div", {}, el("div", {class: "label", text: label}), el("div", {class: "value", text: value}),
       el("div", {class: "unit", text: unit})));
}

function tabs(list) {
  const bar = el("div", {class: "tabs", role: "tablist"});
  const wrap = el("div", {}, bar);
  const buttons = [], panels = [];
  list.forEach((t, n) => {
    const b = el("button", {role: "tab", "aria-selected": n === 0 ? "true" : "false", type: "button"}, t.label,
                 t.count != null ? el("span", {class: "count", text: t.count}) : null);
    const panel = el("div", {class: "panel", role: "tabpanel"}, t.build());
    if (n !== 0) panel.hidden = true;
    b.addEventListener("click", () => select(n));
    b.addEventListener("keydown", ev => {
      if (ev.key === "ArrowRight") { select((n + 1) % list.length); buttons[(n + 1) % list.length].focus(); }
      if (ev.key === "ArrowLeft") { select((n + list.length - 1) % list.length); buttons[(n + list.length - 1) % list.length].focus(); }
    });
    buttons.push(b); panels.push(panel); bar.append(b); wrap.append(panel);
  });
  function select(n) {
    buttons.forEach((b, m) => b.setAttribute("aria-selected", m === n ? "true" : "false"));
    panels.forEach((q, m) => { q.hidden = m !== n; });
  }
  return wrap;
}

// backtests: one row per check, gap to the target in %, 95 % band, simulated value
function bandChart(rows) {
  const W = 900, rowH = 30, L = 250, Rm = 70, T = 26, B = 30;
  const H = T + rows.length * rowH + B;
  const items = rows.map(b => ({b, lo: b.band_low / b.target - 1, hi: b.band_high / b.target - 1, g: b.simulated / b.target - 1,
                                 inside: b.target >= b.band_low && b.target <= b.band_high}));
  const ext = Math.max(0.01, ...items.flatMap(it => [Math.abs(it.lo), Math.abs(it.hi), Math.abs(it.g)]));
  const step = niceStep(ext / 2.5), lim = Math.ceil(ext * 1.05 / step) * step;
  const X = v => L + (v + lim) / (2 * lim) * (W - L - Rm);
  const svg = svgEl("svg", {viewBox: `0 0 ${W} ${H}`, role: "img", tabindex: 0,
                            "aria-label": "Simulated OEP against the targets, gap in percent. Values in the table below."});
  for (let v = -lim; v <= lim + 1e-12; v += step) {
    svg.append(svgEl("line", {x1: X(v), x2: X(v), y1: T - 6, y2: H - B, style: `stroke: var(--grid)`}));
    const t = svgEl("text", {x: X(v), y: H - B + 16, "text-anchor": "middle"});
    t.textContent = (v > 1e-12 ? "+" : "") + (Math.abs(v) < 1e-12 ? "0" : (100 * v).toFixed(step < 0.01 ? 1 : 0)) + " %";
    svg.append(t);
  }
  svg.append(svgEl("line", {x1: X(0), x2: X(0), y1: T - 10, y2: H - B, style: "stroke: var(--ink-2); stroke-width: 1.5; stroke-dasharray: 4 3"}));
  const tt = svgEl("text", {x: X(0), y: T - 14, "text-anchor": "middle", class: "mark"}); tt.textContent = "target"; svg.append(tt);
  const xt = svgEl("text", {x: (L + W - Rm) / 2, y: H - 2, "text-anchor": "middle"});
  xt.textContent = "Gap to the target (simulated / target - 1)"; svg.append(xt);
  let last = null;
  items.forEach((it, n) => {
    const y = T + n * rowH + rowH / 2, b = it.b;
    const g = svgEl("g", {class: "brow"});
    g.append(svgEl("rect", {class: "hit", x: 0, y: y - rowH / 2, width: W, height: rowH, rx: 6, style: "fill: transparent"}));
    if (b.lob !== last && n) svg.append(svgEl("line", {x1: 0, x2: W, y1: y - rowH / 2, y2: y - rowH / 2, style: "stroke: var(--grid)"}));
    const lab = svgEl("text", {x: 4, y: y + 4, class: "lbl"});
    lab.textContent = b.lob !== last ? b.lob : ""; g.append(lab);
    const chk = svgEl("text", {x: L - 14, y: y + 4, "text-anchor": "end"});
    chk.textContent = b.check + " \u00b7 RP " + num(b.return_period, 0); g.append(chk);
    g.append(svgEl("rect", {x: X(it.lo), y: y - 5, width: Math.max(2, X(it.hi) - X(it.lo)), height: 10, rx: 5,
                            style: "fill: var(--s1); opacity: .25"}));
    g.append(svgEl("circle", {cx: X(it.g), cy: y, r: 5, style: "fill: var(--s1); stroke: var(--surface); stroke-width: 2"}));
    const ic = svgEl("text", {x: W - Rm + 14, y: y + 4, style: `fill: var(${it.inside ? "--good" : "--warning"}); font-size: 13px; font-weight: 700`});
    ic.textContent = it.inside ? "\u2714" : "\u26a0"; g.append(ic);
    const ok = svgEl("text", {x: W - Rm + 30, y: y + 4}); ok.textContent = it.inside ? "in band" : "outside"; g.append(ok);
    const title = svgEl("title", {});
    title.textContent = `${b.lob} ${b.check}, RP ${num(b.return_period, 2)}: target ${amount(b.target)}, simulated ` +
      `${amount(b.simulated)} (${pct(b.gap)}), 95 % band ${amount(b.band_low)} - ${amount(b.band_high)}`;
    g.append(title);
    svg.append(g);
    last = b.lob;
  });
  const wrap = el("div", {class: "chart"},
    el("div", {class: "legend"}, el("span", {}, el("span", {class: "dot", style: "background: var(--s1)"}), "simulated"),
       el("span", {}, el("span", {class: "band"}), "95 % band of the simulated value"),
       el("span", {}, el("span", {class: "tline"}), "target")), svg);
  return wrap;
}

// ---------------------------------------------------------------- entities
// A run with perils of several entities is shown by entity (overview, navigation, order of the
// sections), each peril named without its entity folder; a run of one entity is shown as is.
const ENTITY_UNKNOWN = "Inputs not read";
const GROUPS = (() => {
  const groups = new Map();
  R.perils.forEach((p, i) => {
    const entity = p.entity || (p.inputs && p.inputs.entity) || ENTITY_UNKNOWN;
    if (!groups.has(entity)) groups.set(entity, []);
    groups.get(entity).push(i);
  });
  const known = [...groups].filter(([entity]) => entity !== ENTITY_UNKNOWN);
  return groups.has(ENTITY_UNKNOWN) ? [...known, [ENTITY_UNKNOWN, groups.get(ENTITY_UNKNOWN)]] : known;
})();
const GROUPED = GROUPS.filter(([entity]) => entity !== ENTITY_UNKNOWN).length > 1;
function shortName(p) {
  const entity = p.entity || (p.inputs && p.inputs.entity);
  if (!(GROUPED || R.entity) || !entity) return p.name;   // R.entity: report of one entity (reports/<entity>.html)
  const prefix = entity.toLowerCase() + "/";
  return p.name.toLowerCase().startsWith(prefix) && p.name.length > prefix.length ? p.name.slice(prefix.length) : p.name;
}

// ---------------------------------------------------------------- page
function overview() {
  const perils = R.perils;
  const count = s => perils.filter(p => p.status === s).length;
  const card = el("section", {class: "card", id: "overview"}, el("h2", {text: "Run overview"}),
    el("div", {class: "sub", text: (GROUPED ? "One card per peril, by entity" : "One card per peril") + ": STEC in millions of the peril currency, the AEP curve of the catfile below."}));
  card.append(el("div", {class: "tiles"}, statusTile("ALL", "Perils", perils.length, "in the run"),
                 statusTile("OK", "OK", count("OK"), "no warning"),
                 statusTile("WARNING", "Warnings", count("WARNING"), "run, check the warnings"),
                 statusTile("ERROR", "Errors", count("ERROR"), "skipped, no catfile")));
  if (!GROUPED) card.append(el("div", {class: "pgrid"}, perils.map((p, i) => perilCard(p, i))));
  for (const [entity, members] of GROUPED ? GROUPS : []) {
    const currencies = [...new Set(members.map(i => (perils[i].inputs || {}).currency_code).filter(Boolean))];
    const issues = ["WARNING", "ERROR"].map(s => [s, members.filter(i => perils[i].status === s).length]).filter(([, n]) => n);
    card.append(el("div", {class: "ehead"}, el("b", {text: entity}),
      el("span", {text: [members.length + (members.length > 1 ? " perils" : " peril"), ...currencies].join(" \u00b7 ")}),
      issues.map(([s, n]) => el("span", {}, el("span", {class: "icon " + s, text: ICON[s] + " "}),
                                n + " " + s.toLowerCase() + (n > 1 ? "s" : "")))),
      el("div", {class: "pgrid"}, members.map(i => perilCard(perils[i], i))));
  }
  card.append(el("div", {class: "note", text: "Perils are independent: their figures are not added. " +
    "STEC = AEP at RP 200 minus the mean annual loss, on the ReMetrica catfile."}));
  if (R.run_issues.length) card.append(el("div", {class: "callout"}, issueList(R.run_issues)));
  card.append(el("details", {}, el("summary", {text: "All figures as a table"}),
    table(["Peril", "Status", "Entity", "Zone", "Cur.", "Frequency", "LoBs", "STEC", "AEP 200", "OEP 200", "Mean", "Events", "Catfile"],
    perils.map(p => {
      const i = p.inputs || {}, k = p.key || {};
      return [el("a", {href: "#peril-" + perils.indexOf(p), text: p.name}), badge(p.status), i.entity, i.zone,
              i.currency_code, p.frequency ? p.frequency.distribution + " " + num(p.frequency.mean) : "-",
              p.lob_order ? p.lob_order.length : "-", millions(k.stec), millions(k.aep_200), millions(k.oep_200),
              millions(k.mean), p.catfile_events == null ? "-" : amount(p.catfile_events), p.catfile_events == null ? "-" : i.catfile];
    }), [false, false, false, false, false, false, true, true, true, true, true, true, false])));
  return card;
}

function resultsBlock(p) {
  const block = el("div");
  const cur = p.inputs.currency_code;
  const select = el("select", {"aria-label": "Column"}, p.columns.map(c => el("option", {value: c,
                    text: c === TOTAL ? "Total (all LoBs)" : c})));
  const charts = el("div", {class: "charts"}), tab = el("div");
  function draw() {
    const c = select.value, curves = p.curves[c], rps = p.chart_return_periods;
    const first = rps.findIndex((_, i) => (curves.AEP_full[i] || 0) > 0 || (curves.AEP_catfile[i] || 0) > 0);
    const from = Math.max(0, first < 0 ? 0 : rps.findIndex(rp => rp >= rps[first] / 1.5));
    const pts = k => rps.slice(from).map((rp, i) => [rp, curves[k][from + i]]);
    charts.replaceChildren(...["AEP", "OEP"].map(curve => lineChart({
      title: curve + (c === TOTAL ? " - total" : " - " + c), yLabel: cur, endLabels: true, marks: [200],
      series: [{name: "catfile", color: CATFILE_COLOR, points: pts(curve + "_catfile")},
               {name: "full simulation", color: FULL_COLOR, points: pts(curve + "_full")}]})));
    const s = p.summary[c];
    const keep = p.summary_return_periods.map((rp, i) => [rp, i]).filter(([, i]) =>
      [s.AEP_catfile, s.OEP_catfile, s.AEP_full, s.OEP_full].some(v => v[i]));
    const hidden = p.summary_return_periods.length - keep.length;
    tab.replaceChildren(el("h4", {text: `At the return periods of the R Result Report (millions ${cur})`}),
      el("div", {class: "narrow"}, table(["Return period", "AEP catfile", "OEP catfile", "AEP full simulation", "OEP full simulation"],
            keep.map(([rp, i]) => [rp, millions(s.AEP_catfile[i]), millions(s.OEP_catfile[i]),
                                   millions(s.AEP_full[i]), millions(s.OEP_full[i])]), null,
            row => row[0] === 200 ? "hl" : "")),
      hidden ? el("div", {class: "note", text: `${hidden} return periods with no loss are not shown. Full amounts: result_report.xlsx.`}) : null);
  }
  select.addEventListener("change", draw);
  block.append(el("div", {class: "filters"}, el("label", {text: "Column"}), select), charts, tab);
  draw();
  block.append(el("h4", {text: `STEC by column (millions ${cur})`}),
    el("div", {class: "narrow"}, table(["Column", "AEP 200", "Mean annual loss", "STEC", "STEC full simulation", "Gap"],
    p.stec.map(s => [s.column, millions(s.catfile[1]), millions(s.catfile[0]), millions(s.catfile[2]),
                     millions(s.full[2]), pct(s.full[2] ? s.catfile[2] / s.full[2] - 1 : null)]), null,
    row => row[0] === TOTAL ? "hl" : "")),
    el("div", {class: "note", text: "The catfile keeps the years by rank of the total: the total matches the " +
      "full simulation closely, a LoB carries the noise of a catfile-size sample (see Limitations)."}));
  return block;
}

function calibrationBlock(p) {
  const cur = p.inputs.currency_code;
  const grid = el("div", {}, el("div", {class: "note", text: "OEP of every fitted law (exact, with the LoB frequency) against " +
    "the two scenarios, and the simulated OEP of the law used. The law used is drawn thicker, the others are faded."}));
  for (const lob of p.lobs) {
    const card = el("div", {class: "lob"}, el("div", {class: "lhead"}, el("b", {text: lob.name}),
      el("span", {class: "chip", text: lob.law + (lob.custom ? " table" : "")})));
    const rps = lob.chart.return_periods;
    const series = Object.entries(lob.chart.laws).map(([law, values]) => ({
      name: law + (law === lob.law ? " (used)" : ""), color: LAW_COLOR[law] || "--s6",
      width: law === lob.law ? 3 : 1.5, opacity: law === lob.law ? 1 : 0.45, points: rps.map((rp, i) => [rp, values[i]])}));
    series.push({name: "simulated", color: SIM_COLOR, width: 2,
                 points: lob.chart.simulated_return_periods.map((rp, i) => [rp, lob.chart.simulated[i]])});
    if (lob.scenarios.length) series.push({name: "scenarios", marker: true, points: lob.scenarios});
    card.append(lineChart({title: "OEP of the LoB", yLabel: cur, series}));
    const right = el("div");
    const params = lob.custom ? [["Table", lob.table.loss.length + " percentiles, from " + amount(lob.table.loss[0]) +
                                  " to " + amount(lob.table.loss[lob.table.loss.length - 1])]]
                              : Object.entries(lob.remetrica).filter(([k]) => k !== "distribution").map(([k, v]) => [k, param(v)]);
    right.append(el("h4", {text: "ReMetrica parameters (" + (lob.remetrica.distribution || "Custom Distribution") + ")"}),
                 table(["Parameter", "Value"], params));
    if (lob.fits.length) {
      right.append(el("h4", {text: "Fitted laws"}), table(["Law", "Fitting error", "Status"], lob.fits.map(f =>
        [f.chosen ? el("span", {}, f.law, el("span", {class: "chip", text: "used"})) : f.law,
         f.ok ? num(f.error, 2) : "-", f.ok ? "ok" : "failed: " + f.message]), [false, true, false],
        (_, n) => lob.fits[n].chosen ? "hl" : ""));
    }
    right.append(el("div", {class: "note", text: `Miss factor ${num(lob.miss_factor)} \u00b7 LoB frequency ${num(lob.frequency_mean, 5)} ` +
      `a year \u00b7 smallest feasible RP ${num(lob.minimum_return_period, 2)} years \u00b7 PML ${amount(lob.pml)}`}));
    const at = [2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000];
    const rows = at.filter(x => x >= rps[0]).map(x => {
      const i = rps.findIndex(r => r >= x);
      const j = lob.chart.simulated_return_periods.indexOf(x);
      return [x, ...Object.values(lob.chart.laws).map(v => amount(v[i])), j < 0 ? "-" : amount(lob.chart.simulated[j])];
    });
    right.append(el("details", {}, el("summary", {text: "Chart values"}),
      table(["RP", ...Object.keys(lob.chart.laws), "simulated"], rows)));
    card.append(right);
    grid.append(card);
  }
  return grid;
}

function backtestBlock(p) {
  const block = el("div");
  const cur = p.inputs.currency_code;
  const inside = b => b.target != null && b.band_low != null && b.target >= b.band_low && b.target <= b.band_high;
  const outside = p.backtest.filter(b => !inside(b)).length;
  block.append(el("h4", {text: outside ? `${outside} of ${p.backtest.length} targets outside the 95 % band`
                                       : `All ${p.backtest.length} targets within the 95 % band`}));
  block.append(bandChart(p.backtest.filter(b => b.target && b.band_low != null)));
  block.append(el("div", {class: "note", text: "Target: scenario loss (RP1, RP2) or exact OEP of the fitted law " +
    "(RP 200, custom LoBs). The 95 % band is the Monte Carlo uncertainty of the simulated loss: a target outside " +
    "the band means the fitted law does not reproduce it, or too few simulated years."}));
  block.append(el("details", {}, el("summary", {text: `Backtest values (${cur})`}),
    table(["LoB", "Check", "Return period", "Target", "Simulated", "Gap", "95 % band", "Within band"],
    p.backtest.map(b => [b.lob, b.check, num(b.return_period, 2), amount(b.target), amount(b.simulated), pct(b.gap),
      amount(b.band_low) + " - " + amount(b.band_high),
      el("span", {}, el("span", {class: "icon " + (inside(b) ? "good" : "warning"), text: inside(b) ? "\u2714 " : "\u26a0 "}),
         inside(b) ? "yes" : "no")]), [false, false, true, true, true, true, true, false])));
  block.append(el("h4", {text: "Correlation between LoBs: input (simulated)"}));
  const c = p.correlation;
  block.append(el("div", {class: "narrow"}, table(["", ...c.names], c.names.map((n, i) => [n, ...c.input[i].map((v, j) =>
    num(v, 2) + (c.simulated ? " (" + num(c.simulated[i][j], 3) + ")" : ""))]))));
  block.append(el("h4", {text: `Downsizing: full simulation against catfile, total (millions ${cur})`}));
  const keep = ["RP 10", "RP 50", "RP 100", "RP 200", "RP 500", "RP 1000", "mean", "standard deviation"];
  const rows = p.downsizing.filter(d => d.column === TOTAL && keep.includes(d.statistic));
  block.append(el("div", {class: "narrow"}, table(["Curve", "Statistic", "Full simulation", "Catfile", "Gap"],
    rows.map(d => [d.curve, d.statistic, millions(d.full), millions(d.catfile), d.full || d.catfile ? pct(d.gap) : "-"]),
    [false, false, true, true, true], row => row[1] === "RP 200" ? "hl" : "")));
  block.append(el("div", {class: "note", text: "Every column and statistic: backtests/downsizing.csv of the peril."}));
  return block;
}

function inputsBlock(p) {
  const f = p.frequency;
  return el("div", {},
    el("div", {class: "tiles"}, tile("Frequency law", f.distribution, ""), tile("Mean", num(f.mean), "events a year"),
       tile("Variance", num(f.variance), ""), tile("LoBs", p.lob_inputs.length, "lines of business")),
    table(["LoB", "Law", "Threshold", "RP1", "Loss RP1", "RP2", "Loss RP2", "PML", "Miss factor"],
      p.lob_inputs.map(l => [l.name, l.law, amount(l.threshold), num(l.rp1, 2), amount(l.loss1), num(l.rp2, 2),
                             amount(l.loss2), amount(l.pml), num(l.miss_factor)]), [false, false, true, true, true, true, true, true, true]));
}

// ---------------------------------------------------------------- year-on-year
const INDICATORS = {stec: "STEC", aep_200: "AEP 200", oep_200: "OEP 200", mean: "Mean annual loss"};
function yoyValue(step, column, indicator) {
  const f = step.figures[column];
  return f && f[indicator] != null ? f[indicator] : 0;
}
// bars N-1 -> N: published (or recomputed) figure, one bar per step (method for 0b), N figure
function yoyBars(yoy, column, indicator) {
  const steps = yoy.steps, first = steps[0];
  const v0 = yoyValue(first, column, indicator);
  const bars = [{id: first.id, name: first.id === "0a" ? "N-1 published" : "N-1 recomputed", kind: "total", value: v0, start: 0, end: v0}];
  let level = v0;
  for (let n = 1; n < steps.length; n++) {
    const s = steps[n], effect = yoyValue(s, column, indicator) - yoyValue(steps[n - 1], column, indicator);
    bars.push({id: s.id, name: s.id === "0b" ? "Method" : s.name, kind: "effect", value: effect, start: level,
               end: level + effect, computed: s.computed !== "no", noisy: s.noisy, changes: s.changes.length});
    level += effect;
  }
  const last = steps[steps.length - 1], vn = yoyValue(last, column, indicator);
  bars.push({id: "N", name: "N", kind: "total", value: vn, start: 0, end: vn});
  return bars;
}
const nf2 = new Intl.NumberFormat("en-US", {minimumFractionDigits: 2, maximumFractionDigits: 2});
// signed effect in millions; 2 decimals below 0.05 million, so that a small effect does not read "0.0"
function signed(v) {
  if (v == null) return "-";
  const m = Math.abs(v) / 1e6;
  return (v > 0 ? "+" : v < 0 ? "\u2212" : "") + (m > 0 && m < 0.05 ? nf2 : nf1).format(m);
}

function waterfallChart(bars, title, unit, noisyColumn) {
  const W = 980, H = 340, M = {l: 64, r: 10, t: 24, b: 48};
  const slot = (W - M.l - M.r) / bars.length, bw = Math.min(46, slot * 0.6);
  const ends = bars.flatMap(b => [b.start, b.end, 0]);
  const lo = Math.min(...ends), hi = Math.max(...ends);
  const step = niceStep(((hi - lo) || Math.abs(hi) || 1) / 5);
  const ymin = Math.floor(lo / step) * step, ymax = Math.ceil(hi * 1.08 / step) * step || step;
  const Y = v => H - M.b - (v - ymin) / ((ymax - ymin) || 1) * (H - M.t - M.b);
  const svg = svgEl("svg", {viewBox: `0 0 ${W} ${H}`, role: "img", tabindex: 0,
                            "aria-label": title + ". Values in the table below."});
  for (let y = ymin; y <= ymax + 1e-9 * Math.abs(ymax || 1); y += step) {
    svg.append(svgEl("line", {x1: M.l, x2: W - M.r, y1: Y(y), y2: Y(y),
                              style: `stroke: var(${Math.abs(y) < step / 1e6 ? "--axis" : "--grid"})`}));
    const t = svgEl("text", {x: M.l - 6, y: Y(y) + 4, "text-anchor": "end"}); t.textContent = short(y); svg.append(t);
  }
  const yt = svgEl("text", {x: 12, y: M.t - 10}); yt.textContent = unit; svg.append(yt);
  bars.forEach((b, i) => {
    const x = M.l + i * slot + (slot - bw) / 2;
    const top = Y(Math.max(b.start, b.end)), bottom = Y(Math.min(b.start, b.end));
    const color = b.kind === "total" ? "--total" : b.value > 0 ? "--s2" : "--s1";
    const g = svgEl("g", {class: "brow"});
    g.append(svgEl("rect", {class: "hit", x: M.l + i * slot, y: M.t - 18, width: slot, height: H - M.t - M.b + 18 + 40, rx: 6,
                            style: "fill: transparent"}));
    if (b.kind === "total" || Math.abs(b.value) > 0) {
      g.append(svgEl("rect", {x, y: top, width: bw, height: Math.max(1.5, bottom - top), rx: 3, style: `fill: var(${color})`}));
    } else {
      g.append(svgEl("line", {x1: x, x2: x + bw, y1: Y(b.end), y2: Y(b.end), style: "stroke: var(--ink-3); stroke-width: 1.5"}));
    }
    const label = svgEl("text", {x: x + bw / 2, y: top - 6, "text-anchor": "middle",
                                 class: b.kind === "total" || b.value ? "val" : ""});
    label.textContent = b.kind === "total" ? millions(b.value) : b.value ? signed(b.value) : "0";
    g.append(label);
    const id = svgEl("text", {x: x + bw / 2, y: H - M.b + 16, "text-anchor": "middle", class: "sid"});
    id.textContent = b.id + (noisyColumn && b.noisy ? " *" : ""); g.append(id);
    const name = svgEl("text", {x: x + bw / 2, y: H - M.b + 31, "text-anchor": "middle"});
    name.textContent = b.name.length > 13 ? b.name.slice(0, 12) + "\u2026" : b.name; g.append(name);
    const tip = svgEl("title", {});
    tip.textContent = b.kind === "total" ? `${b.name}: ${millions(b.value)} ${unit}`
      : `${b.id} ${b.name}: ${signed(b.value)} ${unit} (${millions(b.start)} \u2192 ${millions(b.end)})` +
        (b.computed ? "" : ", not computed: nothing switched") + (noisyColumn && b.noisy ? ", LoB figure with Monte Carlo noise" : "");
    g.append(tip);
    svg.append(g);
    if (i < bars.length - 1) {
      const nx = M.l + (i + 1) * slot + (slot - bw) / 2;
      svg.append(svgEl("line", {x1: x + bw, x2: nx, y1: Y(b.end), y2: Y(b.end),
                                style: "stroke: var(--ink-3); stroke-width: 1; stroke-dasharray: 3 3"}));
    }
  });
  return el("div", {class: "chart"}, el("div", {class: "ctitle", text: title}),
    el("div", {class: "legend"}, el("span", {}, el("span", {class: "sq", style: "background: var(--total)"}), "N-1 and N"),
       el("span", {}, el("span", {class: "sq", style: "background: var(--s2)"}), "increase"),
       el("span", {}, el("span", {class: "sq", style: "background: var(--s1)"}), "decrease"),
       el("span", {}, el("span", {class: "key", style: "background: var(--ink-3)"}), "no change")), svg);
}

function yoyBlock(p) {
  const y = p.yoy, block = el("div"), cur = p.inputs.currency_code, unit = "millions " + cur;
  if (!y.steps.length) {
    block.append(el("div", {class: "note", text: "No year-on-year analysis for this peril."}));
    if (y.issues.length) block.append(el("div", {class: "callout"}, issueList(y.issues)));
    return block;
  }
  const first = y.steps[0], recomputed = y.steps.find(s => s.id === "0b"), last = y.steps[y.steps.length - 1];
  const v = s => yoyValue(s, TOTAL, "stec");
  const hero = tile("N STEC", millions(v(last)), unit); hero.classList.add("hero");
  block.append(el("div", {class: "sub", text: `Previous year: ${y.previous}. Steps computed: ${y.computed.join(" ") || "none"} ` +
                                           `(${num(y.seconds, 1)} s).`}));
  if (y.issues.length) block.append(el("div", {class: "callout"}, issueList(y.issues)));
  block.append(el("div", {class: "tiles"},
    y.published ? tile("N-1 STEC published", millions(v(first)), unit) : null,
    tile("N-1 STEC recomputed", millions(v(recomputed)), unit), hero,
    tile("Change N / N-1", pct(v(first) ? v(last) / v(first) - 1 : null), y.published ? "against the published figure" : "against the recomputed figure")));
  const column = el("select", {"aria-label": "Column"}, y.columns.map(c => el("option", {value: c, text: c === TOTAL ? "Total (all LoBs)" : c})));
  const indicator = el("select", {"aria-label": "Figure"}, Object.entries(INDICATORS).map(([k, t]) => el("option", {value: k, text: t})));
  const chart = el("div"), tab = el("div"), notice = el("div");
  function draw() {
    const c = column.value, k = indicator.value, bars = yoyBars(y, c, k), lob = c !== TOTAL;
    chart.replaceChildren(waterfallChart(bars, `${INDICATORS[k]} - ${lob ? c : "total"}, previous year to N`, unit, lob));
    notice.replaceChildren(lob ? el("div", {class: "callout"}, el("span", {class: "icon WARNING", text: ICON.WARNING}),
      el("div", {text: "* " + y.notes[0]})) : []);
    tab.replaceChildren(el("h4", {text: `${INDICATORS[k]} by step - ${lob ? c : "total"} (${unit})`}),
      table(["Step", "Name", "Computed", INDICATORS[k], "Effect", "What changed"],
        y.steps.map((s, n) => [s.id, s.name + (lob && s.noisy ? " *" : ""), s.computed,
          s.figures[c] ? millions(s.figures[c][k]) : "-", n ? signed(yoyValue(s, c, k) - yoyValue(y.steps[n - 1], c, k)) : "-",
          s.changes.length ? s.changes.length + (s.changes.length > 1 ? " changes" : " change") : ""]),
        [false, false, false, true, true, false], row => row[0] === "9" || row[0] === first.id ? "hl" : ""));
  }
  column.addEventListener("change", draw); indicator.addEventListener("change", draw);
  block.append(el("div", {class: "filters"}, el("label", {text: "Column"}), column, el("label", {text: "Figure"}), indicator),
               chart, notice, tab);
  draw();
  block.append(el("h4", {text: `Total by step (${unit})`}),
    table(["Step", "Name", "STEC", "Mean annual loss", "AEP 200", "OEP 200", "Diversification benefit",
           ...first.total_aep.filter(([rp]) => rp !== 200).map(([rp]) => "AEP " + rp)],
      y.steps.map(s => { const f = s.figures[TOTAL] || {};
        return [s.id, s.name, millions(f.stec), millions(f.mean), millions(f.aep_200), millions(f.oep_200),
                millions(s.diversification), ...s.total_aep.filter(([rp]) => rp !== 200).map(([, a]) => millions(a))]; }),
      [false, false, ...first.total_aep.map(() => true), true, true, true, true]));
  const changes = y.steps.flatMap(s => s.changes.map(c => [s.id + " " + s.name, c.lob || "(peril)", c.item,
    c.previous || "-", c.current || "-", c.note]));
  block.append(el("h4", {text: "What changed"}),
    changes.length ? table(["Step", "LoB", "Item", "N-1", "N", "Note"], changes, [false, false, false, false, false, false])
                   : el("div", {class: "note", text: "No input changed: the previous year and N have the same inputs."}));
  block.append(el("h4", {text: "Reading the steps"}), el("ul", {}, y.notes.map(t => el("li", {text: t}))),
    el("div", {class: "note", text: "Full figures of every step and column: yoy/yoy.csv; what changed: yoy/yoy_changes.csv; " +
      "waterfall: sheet YoY of result_report.xlsx."}));
  return block;
}

function perilSection(p, index) {
  const card = el("section", {class: "card", id: "peril-" + index});
  card.append(el("h2", {}, shortName(p), badge(p.status)));
  const i = p.inputs;
  if (!i) {
    card.append(el("div", {class: "sub", text: "The inputs of this peril could not be read."}), el("div", {class: "callout"}, issueList(p.issues)));
    return card;
  }
  card.append(el("div", {class: "sub", text: [i.entity, i.peril, i.zone, i.currency, "target year " + i.target_year].join(" \u00b7 ")}));
  if (p.issues.length) card.append(el("div", {class: "callout"}, issueList(p.issues)));
  if (!p.key) {
    card.append(el("div", {class: "note", text: "No results: the peril was not simulated (see the checks)."}));
    return card;
  }
  const unit = "millions " + i.currency_code;
  const hero = tile("STEC", millions(p.key.stec), unit); hero.classList.add("hero");
  card.append(el("div", {class: "tiles"}, hero,
                 tile("AEP 200", millions(p.key.aep_200), unit), tile("OEP 200", millions(p.key.oep_200), unit),
                 tile("Mean annual loss", millions(p.key.mean), unit),
                 tile("Catfile", amount(p.catfile_events), `events, IDs from ${amount(i.first_event_id)}`)));
  card.append(el("div", {class: "note", text: `ReMetrica catfile ${i.catfile}: ${amount(R.settings.catfile_years)} ` +
    `years downsized from ${amount(p.simulated_years)} simulated years (${amount(p.events)} events).`}));
  const out = p.backtest.filter(b => !(b.target >= b.band_low && b.target <= b.band_high)).length;
  card.append(tabs([
    {label: "Results", build: () => resultsBlock(p)},
    {label: "Calibration", count: p.lobs.length + " LoBs", build: () => calibrationBlock(p)},
    {label: "Backtests", count: out ? "\u26a0 " + out : "\u2714", build: () => backtestBlock(p)},
    {label: "Inputs", build: () => inputsBlock(p)},
    ...(p.yoy ? [{label: "Year-on-year", count: p.yoy.issues.some(i => i.severity === "ERROR") ? "\u2716"
                   : p.yoy.issues.length ? "\u26a0 " + p.yoy.issues.length : "\u2714", build: () => yoyBlock(p)}] : [])]));
  return card;
}

function limitations() {
  const card = el("section", {class: "card", id: "limitations"}, el("h2", {text: "Model limitations"}));
  card.append(table(["Topic", "Limitation", "Consequence"], R.limitations.map(l => [l.topic, l.limitation, l.consequence]),
                    [false, false, false]));
  return card;
}

function settings() {
  const s = R.settings;
  const card = el("section", {class: "card", id: "settings"}, el("h2", {text: "Run settings"}));
  card.append(el("div", {class: "narrow"}, table(["Setting", "Value"], [["Run name", R.run_name], ["Model version", R.version], ["Date", R.date],
    ["Input folder", R.inputs_dir], ["Output folder", R.output_dir], ["Settings read from", s.source],
    ["Simulated years", amount(s.simulated_years)], ["Catfile years", amount(s.catfile_years)],
    ["Random seed (fixed)", s.seed], ["Plots", s.plots ? "yes" : "no"],
    ["Full-size catfile", s.full_size_catfile ? "yes" : "no"],
    ...(s.previous_year_inputs ? [["Previous year input folder", s.previous_year_inputs],
                                  ["Previous year output folder", s.previous_year_outputs || "next to its input folder"]] : [])],
    [false, false])));
  card.append(el("h4", {text: "Definitions"}), el("ul", {},
    el("li", {text: "AEP (aggregate exceedance probability): the sum of the losses of a year exceeds the amount once every RP years on average."}),
    el("li", {text: "OEP (occurrence exceedance probability): the largest event loss of a year exceeds the amount once every RP years on average."}),
    el("li", {text: "STEC (short term economic capital): AEP at RP 200 minus the mean annual loss, on the ReMetrica catfile."})));
  return card;
}

// ---------------------------------------------------------------- header, nav (scroll-spy), sections
document.getElementById("title").textContent = R.title;
const meta = document.getElementById("meta");
for (const part of ["Run name: " + R.run_name, R.date, "model v" + R.version,
                    GROUPED ? GROUPS.length + " entities" : null, R.perils.length + " perils"]) if (part) meta.append(el("span", {text: part}));
const pills = document.getElementById("pills");
for (const s of ["OK", "WARNING", "ERROR"]) {
  const n = R.perils.filter(p => p.status === s).length;
  if (n) pills.append(el("span", {class: "pill"}, el("span", {class: "icon " + s, text: ICON[s]}), n + " " + (s === "OK" ? "OK" : s.toLowerCase() + (n > 1 ? "s" : ""))));
}
if (R.run_issues.length) pills.append(el("span", {class: "pill"}, el("span", {class: "icon WARNING", text: ICON.WARNING}),
  R.run_issues.length + " run check" + (R.run_issues.length > 1 ? "s" : "")));
const nav = document.getElementById("nav");
nav.append(el("a", {href: "#overview", text: "Run overview"}));
for (const [entity, members] of GROUPED ? GROUPS : [["Perils", R.perils.map((_, i) => i)]]) {
  nav.append(el("div", {class: "group", text: entity}));
  for (const i of members) nav.append(el("a", {href: "#peril-" + i},
    el("span", {class: "icon " + R.perils[i].status, text: ICON[R.perils[i].status] || ""}), shortName(R.perils[i])));
}
nav.append(el("div", {class: "group", text: "About"}), el("a", {href: "#limitations", text: "Limitations"}),
           el("a", {href: "#settings", text: "Run settings"}));
const main = document.getElementById("main");
main.append(overview());
for (const [, members] of GROUPED ? GROUPS : [["", R.perils.map((_, i) => i)]]) {
  for (const i of members) main.append(perilSection(R.perils[i], i));
}
main.append(limitations(), settings());
const links = [...nav.querySelectorAll("a")];
function spy() {
  let current = links[0];
  for (const a of links) {
    const target = document.querySelector(a.getAttribute("href"));
    if (target && target.getBoundingClientRect().top < window.innerHeight * 0.35) current = a;
  }
  links.forEach(a => a.classList.toggle("active", a === current));
}
window.addEventListener("scroll", spy, {passive: true});
spy();
</script>
</body>
</html>
"""
