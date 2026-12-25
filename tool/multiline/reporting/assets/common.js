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
  if (a >= 1e9) return nf1.format(v / 1e9) + " bn";
  if (a >= 1e6) return nf1.format(v / 1e6) + " M";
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
  const ymaxRaw = Math.max(...all.map(p => p[1]), ...(opts.hlines || []).map(h => h.y || 0), 0) || 1;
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
  // horizontal reference lines (e.g. the mean annual loss), labelled above the line at the right of the plot,
  // away from the start of the curves
  for (const h of opts.hlines || []) {
    if (h.y == null) continue;
    svg.append(svgEl("line", {x1: M.l, x2: W - M.r, y1: Y(h.y), y2: Y(h.y), style: "stroke: var(--ink-2); stroke-width: 1.5; stroke-dasharray: 6 4"}));
    const ht = svgEl("text", {x: W - M.r - 4, y: Y(h.y) - 5, "text-anchor": "end", class: "mark"});
    ht.textContent = h.label; svg.append(ht);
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

