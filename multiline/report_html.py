"""HTML report of the run: <output>/<run>/report.html.

One self-contained file (no internet access needed): run overview, then one section
per peril (key figures, AEP / OEP of the catfile against the full simulation, inputs,
calibration with the OEP of every fitted law against the scenarios, backtests, checks),
the model limitations and the run settings. The content is the JSON of
multiline.report, embedded in the page and drawn by a small script: interactive charts
(crosshair and tooltip, also with the keyboard), every value also in a table.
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
  --page: #f9f9f9; --surface: #ffffff; --ink: #191919; --ink-2: #666666;
  --grid: #e7e7e7; --axis: #c2c2c2; --ring: rgba(11,11,11,0.10); --brand: #2f3e6b; --brand-ink: #ffffff;
  --s1: #257de0; --s2: #f47230; --s3: #00b894; --s4: #f2a600; --s5: #ee7fac; --s6: #008a17;
  --good: #0aac23; --warning: #fbb315; --critical: #dc3c3d; --good-text: #006c10;
}
@media (prefers-color-scheme: dark) {
  :root {
    color-scheme: dark;
    --page: #0b0b0b; --surface: #191919; --ink: #efefef; --ink-2: #9c9c9c;
    --grid: #303030; --axis: #474747; --ring: rgba(255,255,255,0.10); --brand: #2f3e6b; --brand-ink: #ffffff;
    --s1: #338ced; --s2: #e76624; --s3: #00a888; --s4: #d28e05; --s5: #e24d8b; --s6: #0aac23;
    --good-text: #53c556;
  }
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink);
       font: 14px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; }
header.top { background: var(--brand); color: var(--brand-ink); padding: 14px 24px; }
header.top h1 { margin: 0; font-size: 20px; }
header.top .meta { opacity: .85; font-size: 13px; }
.layout { display: flex; align-items: flex-start; }
nav { position: sticky; top: 0; width: 230px; flex: none; max-height: 100vh; overflow: auto; padding: 16px 12px; }
nav a { display: flex; gap: 6px; align-items: center; padding: 4px 8px; border-radius: 6px; color: var(--ink);
        text-decoration: none; }
nav a:hover { background: var(--ring); }
nav .group { margin: 12px 8px 4px; color: var(--ink-2); font-size: 12px; text-transform: uppercase; }
main { flex: 1; min-width: 0; padding: 16px 24px 48px; }
section.card { background: var(--surface); border: 1px solid var(--ring); border-radius: 10px; padding: 18px 20px;
               margin: 0 0 20px; }
h2 { margin: 0 0 4px; font-size: 20px; display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
h3 { margin: 22px 0 8px; font-size: 15px; color: var(--brand); border-bottom: 2px solid var(--brand);
     padding-bottom: 3px; }
@media (prefers-color-scheme: dark) { h3 { color: var(--ink); } }
h4 { margin: 14px 0 6px; font-size: 14px; }
.sub { color: var(--ink-2); margin-bottom: 10px; }
.tiles { display: flex; flex-wrap: wrap; gap: 12px; margin: 12px 0; }
.tile { border: 1px solid var(--ring); border-radius: 8px; padding: 10px 14px; min-width: 160px; }
.tile .label { color: var(--ink-2); font-size: 12px; }
.tile .value { font-size: 22px; font-weight: 600; }
.tile .unit { color: var(--ink-2); font-size: 12px; }
table { border-collapse: collapse; margin: 6px 0 10px; font-size: 13px; }
th, td { padding: 4px 10px; border-bottom: 1px solid var(--grid); text-align: left; vertical-align: top; }
th { color: var(--ink-2); font-weight: 600; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.scroll { overflow-x: auto; }
.badge { display: inline-flex; gap: 4px; align-items: center; font-size: 12px; font-weight: 600; padding: 2px 8px;
         border-radius: 10px; border: 1px solid var(--ring); }
.icon { font-weight: 700; }
.icon.OK, .icon.good { color: var(--good); }
.icon.WARNING, .icon.warning { color: var(--warning); }
.icon.ERROR, .icon.critical { color: var(--critical); }
.filters { display: flex; gap: 10px; align-items: center; margin: 8px 0; }
select { font: inherit; padding: 3px 6px; border-radius: 6px; border: 1px solid var(--axis); background: var(--surface);
         color: var(--ink); }
.charts { display: flex; flex-wrap: wrap; gap: 16px; }
.chart { flex: 1 1 420px; min-width: 320px; position: relative; }
.chart .ctitle { font-weight: 600; margin-bottom: 2px; }
.legend { display: flex; flex-wrap: wrap; gap: 12px; font-size: 12px; color: var(--ink-2); margin: 2px 0 4px; }
.legend span.key { display: inline-block; width: 16px; height: 2px; vertical-align: middle; margin-right: 5px; }
.legend span.dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; vertical-align: middle;
                   margin-right: 5px; background: var(--ink); }
svg { display: block; width: 100%; height: auto; overflow: visible; }
svg text { fill: var(--ink-2); font-size: 11px; font-variant-numeric: tabular-nums; }
svg:focus { outline: 2px solid var(--s1); outline-offset: 2px; }
.tip { position: absolute; pointer-events: none; background: var(--surface); border: 1px solid var(--ring);
       border-radius: 6px; padding: 6px 9px; font-size: 12px; box-shadow: 0 2px 8px rgba(0,0,0,.15); display: none;
       z-index: 5; white-space: nowrap; }
.tip .head { color: var(--ink-2); margin-bottom: 2px; }
.tip .row { display: flex; gap: 8px; align-items: center; }
.tip .row b { font-variant-numeric: tabular-nums; }
.tip .row span.key { width: 12px; height: 2px; display: inline-block; }
.tip .row .name { color: var(--ink-2); }
details { margin: 4px 0 12px; }
summary { cursor: pointer; color: var(--ink-2); font-size: 13px; }
.lobs { display: grid; grid-template-columns: repeat(auto-fill, minmax(460px, 1fr)); gap: 16px; }
.lob { border: 1px solid var(--ring); border-radius: 8px; padding: 10px 12px; }
.note { color: var(--ink-2); font-size: 12px; }
ul.issues { padding-left: 0; list-style: none; margin: 6px 0; }
ul.issues li { margin: 4px 0; display: flex; gap: 8px; }
ul.issues .code { color: var(--ink-2); font-size: 12px; }
@media print { nav { display: none; } section.card { break-inside: avoid-page; } }
</style>
</head>
<body>
<header class="top"><h1 id="title"></h1><div class="meta" id="meta"></div></header>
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
  return el("span", {class: "badge"}, el("span", {class: "icon " + status, text: ICON[status] || ""}), status);
}
function table(headers, rows, numeric) {
  numeric = numeric || headers.map((_, i) => i > 0);
  const head = el("tr", {}, headers.map((h, i) => el("th", {class: numeric[i] ? "num" : "", text: h})));
  const body = rows.map(row => el("tr", {}, row.map((cell, i) =>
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
    svg.append(svgEl("path", {d, style: `fill: none; stroke: var(${s.color}); stroke-width: ${s.width || 2}; stroke-linejoin: round`}));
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

// ---------------------------------------------------------------- page
function overview() {
  const perils = R.perils;
  const count = s => perils.filter(p => p.status === s).length;
  const card = el("section", {class: "card", id: "overview"}, el("h2", {text: "Run overview"}));
  card.append(el("div", {class: "tiles"}, tile("Perils", perils.length, "in the run"), tile("OK", count("OK"), ""),
                 tile("Warnings", count("WARNING"), "run, check the warnings"),
                 tile("Errors", count("ERROR"), "skipped, no catfile")));
  card.append(table(["Peril", "Status", "Entity", "Zone", "Currency", "Frequency", "LoBs", "STEC", "AEP 200",
                     "OEP 200", "Mean annual loss", "Catfile events", "Catfile"],
    perils.map(p => {
      const i = p.inputs || {}, k = p.key || {};
      return [el("a", {href: "#peril-" + perils.indexOf(p), text: p.name}), badge(p.status), i.entity, i.zone,
              i.currency_code, p.frequency ? p.frequency.distribution + " " + num(p.frequency.mean) : "-",
              p.lob_order ? p.lob_order.length : "-", millions(k.stec), millions(k.aep_200), millions(k.oep_200),
              millions(k.mean), p.catfile_events == null ? "-" : amount(p.catfile_events), p.catfile_events == null ? "-" : i.catfile];
    }), [false, false, false, false, false, false, true, true, true, true, true, true, false]));
  card.append(el("div", {class: "note", text: "Amounts in millions of the currency of each peril, from the ReMetrica " +
    "catfile. STEC = AEP at RP 200 minus the mean annual loss. Perils are independent: their figures are not added."}));
  if (R.run_issues.length) { card.append(el("h3", {text: "Run checks"}), issueList(R.run_issues)); }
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
    // start the axis just before the first return period with a loss (no long flat zero part)
    const first = rps.findIndex((_, i) => (curves.AEP_full[i] || 0) > 0 || (curves.AEP_catfile[i] || 0) > 0);
    const from = Math.max(0, first < 0 ? 0 : rps.findIndex(rp => rp >= rps[first] / 1.5));
    const pts = k => rps.slice(from).map((rp, i) => [rp, curves[k][from + i]]);
    charts.replaceChildren(...["AEP", "OEP"].map(curve => lineChart({
      title: curve + (c === TOTAL ? " - total" : " - " + c), yLabel: cur, endLabels: true,
      series: [{name: "catfile", color: CATFILE_COLOR, points: pts(curve + "_catfile")},
               {name: "full simulation", color: FULL_COLOR, points: pts(curve + "_full")}]})));
    const s = p.summary[c];
    tab.replaceChildren(el("h4", {text: `AEP and OEP at the return periods of the R Result Report (${cur})`}),
      table(["Return period", "AEP catfile", "OEP catfile", "AEP full simulation", "OEP full simulation"],
            p.summary_return_periods.map((rp, i) => [rp, amount(s.AEP_catfile[i]), amount(s.OEP_catfile[i]),
                                                       amount(s.AEP_full[i]), amount(s.OEP_full[i])])));
  }
  select.addEventListener("change", draw);
  block.append(el("div", {class: "filters"}, el("label", {text: "Column"}), select), charts, tab);
  draw();
  return block;
}

function calibrationBlock(p) {
  const cur = p.inputs.currency_code;
  const grid = el("div", {class: "lobs"});
  for (const lob of p.lobs) {
    const card = el("div", {class: "lob"}, el("h4", {}, lob.name + " - " + lob.law + (lob.custom ? " table" : "")));
    const rps = lob.chart.return_periods;
    const series = Object.entries(lob.chart.laws).map(([law, values]) => ({
      name: law + (law === lob.law ? " (used)" : ""), color: LAW_COLOR[law] || "--s6",
      width: law === lob.law ? 3 : 1.5, points: rps.map((rp, i) => [rp, values[i]])}));
    series.push({name: "simulated", color: SIM_COLOR, width: 2,
                 points: lob.chart.simulated_return_periods.map((rp, i) => [rp, lob.chart.simulated[i]])});
    if (lob.scenarios.length) series.push({name: "scenarios", marker: true, points: lob.scenarios});
    card.append(lineChart({title: "OEP of the LoB", yLabel: cur, series}));
    const params = lob.custom ? [["Table", lob.table.loss.length + " percentiles, from " + amount(lob.table.loss[0]) +
                                  " to " + amount(lob.table.loss[lob.table.loss.length - 1])]]
                              : Object.entries(lob.remetrica).filter(([k]) => k !== "distribution").map(([k, v]) => [k, param(v)]);
    card.append(table(["ReMetrica parameter (" + (lob.remetrica.distribution || "Custom Distribution") + ")", "Value"], params));
    card.append(el("div", {class: "note", text: `Miss factor ${num(lob.miss_factor)}; LoB frequency ${num(lob.frequency_mean, 5)} ` +
      `events a year; smallest feasible return period ${num(lob.minimum_return_period, 2)} years; PML ${amount(lob.pml)}.`}));
    if (lob.fits.length) {
      card.append(table(["Law", "Fitting error", "Status"], lob.fits.map(f => [f.law + (f.chosen ? " (used)" : ""),
        f.ok ? num(f.error, 2) : "-", f.ok ? "ok" : "failed: " + f.message]), [false, true, false]));
    }
    const at = [2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000];
    const rows = at.filter(x => x >= rps[0]).map(x => {
      const i = rps.findIndex(r => r >= x);
      const j = lob.chart.simulated_return_periods.indexOf(x);
      return [x, ...Object.values(lob.chart.laws).map(v => amount(v[i])), j < 0 ? "-" : amount(lob.chart.simulated[j])];
    });
    card.append(el("details", {}, el("summary", {text: "Chart values"}),
      table(["Return period", ...Object.keys(lob.chart.laws), "simulated"], rows)));
    grid.append(card);
  }
  return grid;
}

function backtestBlock(p) {
  const block = el("div");
  const cur = p.inputs.currency_code;
  block.append(el("h4", {text: `Simulated OEP against the scenarios (${cur})`}));
  block.append(table(["LoB", "Check", "Return period", "Target", "Simulated", "Gap", "95 % band", "Within band"],
    p.backtest.map(b => {
      const inside = b.target != null && b.band_low != null && b.target >= b.band_low && b.target <= b.band_high;
      return [b.lob, b.check, num(b.return_period, 2), amount(b.target), amount(b.simulated), pct(b.gap),
              amount(b.band_low) + " - " + amount(b.band_high),
              el("span", {}, el("span", {class: "icon " + (inside ? "good" : "warning"), text: inside ? "\u2714 " : "\u26a0 "}),
                 inside ? "yes" : "no")];
    }), [false, false, true, true, true, true, true, false]));
  block.append(el("div", {class: "note", text: "Target: scenario loss (RP1, RP2) or exact OEP of the fitted law " +
    "(RP 200, custom LoBs). The 95 % band is the Monte Carlo uncertainty of the simulated loss: a target outside " +
    "the band means the fitted law does not reproduce it, or too few simulated years."}));
  block.append(el("h4", {text: "Correlation between LoBs: input (simulated)"}));
  const c = p.correlation;
  block.append(table(["", ...c.names], c.names.map((n, i) => [n, ...c.input[i].map((v, j) =>
    num(v, 2) + (c.simulated ? " (" + num(c.simulated[i][j], 3) + ")" : ""))])));
  block.append(el("h4", {text: `Downsizing: full simulation against catfile, total (${cur})`}));
  const keep = ["RP 10", "RP 50", "RP 100", "RP 200", "RP 500", "RP 1000", "mean", "standard deviation"];
  const rows = p.downsizing.filter(d => d.column === TOTAL && keep.includes(d.statistic));
  block.append(table(["Curve", "Statistic", "Full simulation", "Catfile", "Gap"],
    rows.map(d => [d.curve, d.statistic, amount(d.full), amount(d.catfile), d.full || d.catfile ? pct(d.gap) : "-"]),
    [false, false, true, true, true]));
  block.append(el("div", {class: "note", text: "Every column and statistic: backtests/downsizing.csv of the peril."}));
  return block;
}

function perilSection(p, index) {
  const card = el("section", {class: "card", id: "peril-" + index});
  card.append(el("h2", {}, p.name, badge(p.status)));
  const i = p.inputs;
  if (!i) {
    card.append(el("div", {class: "sub", text: "The inputs of this peril could not be read."}), issueList(p.issues));
    return card;
  }
  card.append(el("div", {class: "sub", text: [i.entity, i.peril, i.zone, i.currency, "target year " + i.target_year]
    .join(" \u00b7 ")}));
  if (p.issues.length) card.append(el("h3", {text: "Checks"}), issueList(p.issues));
  if (!p.key) {
    card.append(el("div", {class: "note", text: "No results: the peril was not simulated (see the checks)."}));
    return card;
  }
  const unit = "millions " + i.currency_code;
  card.append(el("div", {class: "tiles"}, tile("STEC", millions(p.key.stec), unit),
                 tile("AEP 200", millions(p.key.aep_200), unit), tile("OEP 200", millions(p.key.oep_200), unit),
                 tile("Mean annual loss", millions(p.key.mean), unit),
                 tile("Catfile", amount(p.catfile_events), `events, IDs from ${amount(i.first_event_id)}`)));
  card.append(el("div", {class: "note", text: `ReMetrica catfile ${i.catfile}: ${amount(R.settings.catfile_years)} ` +
    `years downsized from ${amount(p.simulated_years)} simulated years (${amount(p.events)} events).`}));
  card.append(el("h3", {text: "Results"}), resultsBlock(p));
  card.append(el("h4", {text: `By column (${unit})`}));
  card.append(table(["Column", "AEP 200", "Mean annual loss", "STEC", "STEC full simulation", "Gap"],
    p.stec.map(s => [s.column, millions(s.catfile[1]), millions(s.catfile[0]), millions(s.catfile[2]),
                     millions(s.full[2]), pct(s.full[2] ? s.catfile[2] / s.full[2] - 1 : null)])));
  card.append(el("div", {class: "note", text: "The catfile keeps the years by rank of the total: the total matches the " +
    "full simulation closely, a LoB carries the noise of a catfile-size sample (see Limitations)."}));
  card.append(el("h3", {text: "Inputs"}));
  card.append(el("div", {text: `Frequency: ${p.frequency.distribution}, mean ${num(p.frequency.mean)} events a year, ` +
    `variance ${num(p.frequency.variance)}.`}));
  card.append(table(["LoB", "Law", "Threshold", "RP1", "Loss RP1", "RP2", "Loss RP2", "PML", "Miss factor"],
    p.lob_inputs.map(l => [l.name, l.law, amount(l.threshold), num(l.rp1, 2), amount(l.loss1), num(l.rp2, 2),
                           amount(l.loss2), amount(l.pml), num(l.miss_factor)]), [false, false, true, true, true, true, true, true, true]));
  card.append(el("h3", {text: "Calibration"}));
  card.append(el("div", {class: "note", text: "OEP of every fitted law (exact, with the LoB frequency) against the " +
    "two scenarios, and the simulated OEP of the law used."}));
  card.append(calibrationBlock(p));
  card.append(el("h3", {text: "Backtests"}), backtestBlock(p));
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
  card.append(table(["Setting", "Value"], [["Run name", R.run_name], ["Model version", R.version], ["Date", R.date],
    ["Input folder", R.inputs_dir], ["Output folder", R.output_dir], ["Settings read from", s.source],
    ["Simulated years", amount(s.simulated_years)], ["Catfile years", amount(s.catfile_years)],
    ["Random seed (fixed)", s.seed], ["Plots", s.plots ? "yes" : "no"],
    ["Full-size catfile", s.full_size_catfile ? "yes" : "no"]], [false, false]));
  card.append(el("h4", {text: "Definitions"}), el("ul", {},
    el("li", {text: "AEP (aggregate exceedance probability): the sum of the losses of a year exceeds the amount once every RP years on average."}),
    el("li", {text: "OEP (occurrence exceedance probability): the largest event loss of a year exceeds the amount once every RP years on average."}),
    el("li", {text: "STEC (short term economic capital): AEP at RP 200 minus the mean annual loss, on the ReMetrica catfile."})));
  return card;
}

document.getElementById("title").textContent = R.title;
document.getElementById("meta").textContent = `${R.run_name} \u00b7 ${R.date} \u00b7 model v${R.version} \u00b7 ` +
  `${R.perils.length} peril(s)`;
const nav = document.getElementById("nav");
nav.append(el("a", {href: "#overview", text: "Run overview"}), el("div", {class: "group", text: "Perils"}));
R.perils.forEach((p, i) => nav.append(el("a", {href: "#peril-" + i},
  el("span", {class: "icon " + p.status, text: ICON[p.status] || ""}), p.name)));
nav.append(el("div", {class: "group", text: "About"}), el("a", {href: "#limitations", text: "Limitations"}),
           el("a", {href: "#settings", text: "Run settings"}));
const main = document.getElementById("main");
main.append(overview());
R.perils.forEach((p, i) => main.append(perilSection(p, i)));
main.append(limitations(), settings());
</script>
</body>
</html>
"""
