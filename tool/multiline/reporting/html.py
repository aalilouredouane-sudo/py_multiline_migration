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
content is the JSON of multiline.reporting.content, embedded in the page and drawn by a small
script: interactive charts (crosshair and tooltip, also with the keyboard), every value also in
a table, light and dark mode, a print layout with every tab shown.

The page, its style sheet and its script are in assets/ (report.html, report.css, report.js);
they are inlined in each report, which stays one file without external resource.
"""

import json
from pathlib import Path

ASSETS_DIR = Path(__file__).resolve().parent / "assets"


def _json(data):
    """JSON safe inside a <script> element."""
    return (json.dumps(data, allow_nan=False, separators=(",", ":"))
            .replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


def write_html_report(path, run_report):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    title = run_report["title"]
    html = (template().replace("__TITLE__", title.replace("<", "&lt;"))
            .replace("__DATA__", _json(run_report)))
    path.write_text(html, encoding="utf-8")
    return path


def template():
    """Page of the report (assets/report.html) with its style sheet and script inlined (one file)."""
    def asset(name):
        return (ASSETS_DIR / name).read_text(encoding="utf-8")
    return asset("report.html").replace("__STYLE__", asset("report.css")).replace("__SCRIPT__", asset("report.js"))
