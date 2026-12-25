"""HTML report of the run: <output>/<run>/report.html.

One self-contained file (no internet access needed). A header with the status of the
run; the run overview with one card per peril (status, STEC, AEP / OEP 200, mean annual
loss and a small AEP curve of the catfile); then one section per peril with its key
figures and four tabs: Results (AEP / OEP of the catfile against the full simulation,
STEC by line of business), Calibration (OEP of every fitted
law against the scenarios, one card per LoB), Backtests (simulated value and 95 % band
against each target, correlation, downsizing) and Inputs; the model limitations and the
run settings. A run with the perils of several entities is shown by entity (overview,
navigation, order of the sections); a run of one entity is shown without grouping. The
content is the JSON of multiline.reporting.content, embedded in the page and drawn by a small
script: interactive charts (crosshair and tooltip, also with the keyboard), every value also in
a table, light and dark mode, a print layout with every tab shown.

The page, its style sheet and its script are in assets/ (report.html, report.css, common.js + report.js);
they are inlined in each report, which stays one file without external resource. The decision helper
page (multiline.decision.outputs) uses the same page, style sheet and common.js.
"""

import json
from pathlib import Path

ASSETS_DIR = Path(__file__).resolve().parent / "assets"


def _json(data):
    """JSON safe inside a <script> element."""
    return (json.dumps(data, allow_nan=False, separators=(",", ":"))
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


# Content of the Excel report only (AEP / OEP at the return periods of the R Result Report)
EXCEL_ONLY = ("summary", "summary_return_periods")
CHART_DIGITS = 4          # significant digits of the points of the charts (an axis shows 3 at most)
CURVE_STEP = 2            # one return period in CURVE_STEP on the AEP / OEP charts (the report ones always kept)
CALIBRATION_STEP = 3      # one point in CALIBRATION_STEP on the calibration charts (smooth curves)


def _rounded(values):
    """Points of a chart with CHART_DIGITS significant digits (lists and dictionaries of them)."""
    if isinstance(values, dict):
        return {key: _rounded(value) for key, value in values.items()}
    if isinstance(values, list):
        return [_rounded(value) for value in values]
    if isinstance(values, float):
        return float(f"{values:.{CHART_DIGITS}g}")
    return values


def _every(values, step):
    """One value in step, the last one always kept."""
    kept = values[::step]
    return kept if (len(values) - 1) % step == 0 else kept + values[-1:]


def _lob_chart(chart):
    """Calibration chart of a LoB with one point in CALIBRATION_STEP of each curve."""
    def thin(values):
        return _rounded(_every(values, CALIBRATION_STEP))
    return {"return_periods": thin(chart["return_periods"]),
            "laws": {law: thin(values) for law, values in chart["laws"].items()},
            "simulated_return_periods": _every(chart["simulated_return_periods"], CALIBRATION_STEP),
            "simulated": thin(chart["simulated"])}


def html_peril(peril, report_return_periods):
    """Content of a peril for the HTML report: what the page shows, with lighter charts (the Excel report and
    the tables of details/ keep every value)."""
    peril = {key: value for key, value in peril.items() if key not in EXCEL_ONLY}
    if "curves" in peril:
        rps = peril["chart_return_periods"]
        kept = [i for i, rp in enumerate(rps)
                if i % CURVE_STEP == 0 or rp in report_return_periods or i == len(rps) - 1]
        peril["chart_return_periods"] = [rps[i] for i in kept]
        peril["curves"] = {column: {name: _rounded([values[i] for i in kept]) for name, values in curves.items()}
                           for column, curves in peril["curves"].items()}
    if "downsizing" in peril:     # the page shows the total; every column is in details/backtest_downsizing.csv
        peril["downsizing"] = [row for row in peril["downsizing"] if row["column"] == peril["columns"][0]]
    if "lobs" in peril:
        peril["lobs"] = [{**lob, "chart": _lob_chart(lob["chart"])} if "chart" in lob else lob for lob in peril["lobs"]]
    return peril


def write_html_report(path, run_report):
    """Write report.html: the template with the run figures embedded as JSON."""
    path = Path(path)
    run_report = {**run_report, "perils": [html_peril(peril, run_report["report_return_periods"])
                                           for peril in run_report["perils"]]}
    path.parent.mkdir(parents=True, exist_ok=True)
    title = run_report["title"]
    html = (template().replace("__TITLE__", title.replace("<", "&lt;"))
            .replace("__DATA__", _json(run_report)))
    path.write_text(html, encoding="utf-8")
    return path


def template(script="report.js"):
    """Page of a report (assets/report.html) with its style sheet and script inlined (one file). The script
    is assets/common.js (helpers and charts shared by the pages) followed by the script of the page:
    report.js for the run report, decision_helper.js for the decision helper."""
    def asset(name):
        return (ASSETS_DIR / name).read_text(encoding="utf-8")
    return (asset("report.html").replace("__STYLE__", asset("report.css"))
            .replace("__SCRIPT__", asset("common.js") + asset(script)))
