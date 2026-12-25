"""Outputs of a decision helper run (layout in multiline.common.layout):

    decision_helper.html        one self-contained page: method, summary of every LoB, then one section
                                per peril with a card per LoB (OEP of every law against the scenarios
                                and the PML, what each law implies, flags)
    decision_helper.xlsx        Read me, LoBs (one row per LoB), Laws (one row per LoB and law)
    proposed_inputs/<peril>/Distributions_LoB.csv   law proposed for each scenario LoB
    details/decision_helper_lobs.csv, details/decision_helper_laws.csv   the two tables of the workbook

The content is built once (build_content) as plain dictionaries, shared by the page and the workbook.
"""

import math
from pathlib import Path

import numpy as np
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from multiline import __version__
from multiline.common.layout import (DECISION_LAWS_TABLE, DECISION_LOBS_TABLE, DISTRIBUTIONS_FILE, PROPOSED_INPUTS_DIR,
                                     table_path)
from multiline.decision.analysis import (COMPARED_LAWS, DEFAULT_LAW, KEY_RETURN_PERIOD, RETURN_PERIODS,
                                         SPREAD_LIMIT, TAIL_RETURN_PERIOD)
from multiline.frequency.laws import minimum_return_period
from multiline.inputs.checks import peril_status
from multiline.reporting.content import _inputs, describe_issue
from multiline.reporting.excel import AMOUNT, HEADER_FILL, HEADER_FONT, NOTE_FONT, RATIO
from multiline.reporting.html import _json, template
from multiline.reporting.tables import write_csv
from multiline.severity.oep import oep_loss

CHART_POINTS = 60          # return periods drawn on the chart of a LoB
CHART_MAX_RP = 2000
TITLE = "Man-made multiline model - decision helper (severity laws)"

LOB_COLUMNS = ["entity", "peril", "lob", "type", "frequency", "events_per_exceedance_loss_1",
               "events_per_exceedance_loss_2", "current_law", "proposed_law", "change",
               f"spread_rp_{KEY_RETURN_PERIOD}", f"spread_rp_{TAIL_RETURN_PERIOD}", "flags"]
LAW_COLUMNS = (["entity", "peril", "lob", "law", "fitted", "reproduces_scenarios", "current", "proposed",
                "mean_event_loss", "mean_annual_loss", "pml_return_period", "gpd_shape", "message"]
               + [f"oep_{rp}" for rp in RETURN_PERIODS])

METHOD = [
    "For a scenario LoB, the Lognormal, the Weibull and the Generalized Pareto (GPD) have two parameters for "
    "two scenario points: each of them goes exactly through both scenarios. Their fitting error is 0, it "
    "cannot tell them apart.",
    "The laws differ outside the two points: below RP1, beyond RP2 and on the mean. This page shows what "
    "each law implies, so that the choice is made on what matters: the losses in the tail, at RP "
    f"{KEY_RETURN_PERIOD} (STEC) and beyond, against the PML.",
    "The frequency matters: the scenarios are points of the OEP (largest loss of the year), so the frequency "
    "of the LoB decides which share of its events exceeds each scenario loss (shown on each LoB) and the shape of "
    "the severity. With the same scenarios, a lower frequency implies a shorter tail, a higher one a heavier "
    "tail: run the decision helper again after a change of frequency or miss factor.",
    f"The {DEFAULT_LAW.value} is proposed by default: it is the middle law of the three in about half of the "
    "LoBs, it never degenerates (no upper bound, finite mean) and its tail moves less than the GPD one when a "
    "scenario moves. Another law is possible with a justification (knowledge of the risk, loss history, "
    "expert view).",
    f"Flags: the laws differ by more than {SPREAD_LIMIT:.0%} at RP {KEY_RETURN_PERIOD} (the choice matters); "
    "the scenarios imply an infinite mean or losses that stop before the PML (review the scenarios); the "
    f"proposed or current law reaches the PML before RP {KEY_RETURN_PERIOD}. A LoB without flag: any of the three laws "
    "gives close results.",
    "A change of law shows in the year-on-year analysis at the step of the laws.",
]
DEFAULT_RULE = [
    "Flag DH-GPD-HEAVY or DH-GPD-BOUNDED: review the scenarios first (no law fixes inconsistent scenarios).",
    "Otherwise take the Lognormal (the proposed law).",
    "Change it only with a reason: a tail heavier than the Lognormal one is expected beyond the second scenario "
    "(risk known for extreme losses, Lognormal loss at RP 1000 judged too low against the PML) -> Generalized "
    "Pareto, if its shape is between 0 and 1; a lighter tail is expected -> Weibull.",
]
HOW_TO = [
    "Look first at the LoBs with flags (summary below), then at the curves of their card.",
    f"Copy proposed_inputs/<peril>/{DISTRIBUTIONS_FILE} into the peril folder of the inputs, or edit the "
    f"{DISTRIBUTIONS_FILE} of the inputs, and change a law where you have a reason to.",
    "Run the model (python main.py <inputs> <outputs> calibration): the Calibration tab of report.html shows the "
    "law used.",
]


def _number(value):
    if value is None:
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _law_name(law):
    return law.value if law is not None else None


def _lob_content(advice):
    lob = {"name": advice.name, "custom": advice.custom, "miss_factor": advice.miss_factor,
           "frequency_mean": _number(advice.frequency.mean),
           "minimum_return_period": _number(minimum_return_period(advice.frequency)),
           "current": _law_name(advice.current_law), "proposed": _law_name(advice.proposed_law),
           "changes": advice.changes, "flags": list(advice.flags),
           "spread_key": _number(advice.spread_key), "spread_tail": _number(advice.spread_tail),
           "events_per_exceedance": [_number(v) for v in advice.events_per_exceedance]}
    if advice.custom:
        return lob
    s = advice.scenario
    lob.update({"threshold": s.threshold, "pml": s.pml,
                "scenarios": [[s.return_period_1, s.loss_1], [s.return_period_2, s.loss_2]], "laws": []})
    start = max(1.0, lob["minimum_return_period"] or 1.0) * 1.0001
    chart_rps = np.geomspace(start, CHART_MAX_RP, CHART_POINTS)
    chart = {}
    for law, view in advice.laws.items():
        lob["laws"].append({
            "law": law.value, "ok": view.ok, "reproduces": view.reproduces, "message": view.message,
            "compared": law in COMPARED_LAWS, "current": law is advice.current_law,
            "proposed": law is advice.proposed_law,
            "mean_event_loss": _number(view.mean_event_loss), "mean_annual_loss": _number(view.mean_annual_loss),
            "pml_return_period": None if not view.ok else ("inf" if math.isinf(view.pml_return_period)
                                                           else _number(view.pml_return_period)),
            "shape": _number(view.shape), "oep": [_number(v) for v in view.oep]})
        if view.ok:
            values = np.atleast_1d(oep_loss(advice.frequency, view.severity, chart_rps, s.pml))
            chart[law.value] = [_number(float(f"{v:.4g}")) for v in values]
    lob["chart"] = {"return_periods": [float(f"{rp:.4g}") for rp in chart_rps], "laws": chart}
    return lob


def build_content(settings, inputs_dir, output_dir, run_log, perils, advices, started):
    """Content of the page and of the workbook. perils: {name: (PerilInputs or None, IssueLog)};
    advices: {name: PerilAdvice} of the perils whose inputs passed the checks."""
    peril_content = []
    for name, (peril, log) in perils.items():
        item = {"name": name, "status": peril_status(peril, log), "issues": [describe_issue(i) for i in log.issues]}
        if peril is not None:
            item["entity"] = peril.parameters.entity
            item["inputs"] = _inputs(peril)
            item["distributions_file"] = peril.current_laws is not None
        if name in advices:
            item["lobs"] = [_lob_content(advice) for advice in advices[name].lobs.values()]
        peril_content.append(item)
    return {"title": TITLE, "version": __version__, "run_name": settings.run_name if settings else "run",
            "date": f"{started:%Y-%m-%d %H:%M}", "inputs_dir": str(inputs_dir), "output_dir": str(output_dir),
            "default_law": DEFAULT_LAW.value, "key_rp": KEY_RETURN_PERIOD, "tail_rp": TAIL_RETURN_PERIOD,
            "spread_limit": SPREAD_LIMIT, "return_periods": list(RETURN_PERIODS),
            "method": METHOD, "default_rule": DEFAULT_RULE, "how_to": HOW_TO,
            "distributions_file": DISTRIBUTIONS_FILE,
            "proposed_dir": PROPOSED_INPUTS_DIR,
            "run_issues": [describe_issue(i) for i in run_log.issues], "perils": peril_content}


# ------------------------------------------------------------------------------- tables

def lob_rows(content):
    for peril in content["perils"]:
        for lob in peril.get("lobs", []):
            per = lob["events_per_exceedance"] or [None, None]
            yield [peril["entity"], peril["name"], lob["name"], "custom" if lob["custom"] else "scenarios",
                   lob["frequency_mean"], per[0], per[1], lob["current"], lob["proposed"],
                   "yes" if lob["changes"] else "no", lob["spread_key"], lob["spread_tail"], " ".join(lob["flags"])]


def law_rows(content):
    """Yield one row per peril, LoB and law for the laws table."""
    for peril in content["perils"]:
        for lob in peril.get("lobs", []):
            for law in lob.get("laws", []):
                pml_rp = law["pml_return_period"]
                yield ([peril["entity"], peril["name"], lob["name"], law["law"], "yes" if law["ok"] else "no",
                        "yes" if law["reproduces"] else "no", "yes" if law["current"] else "no",
                        "yes" if law["proposed"] else "no", law["mean_event_loss"], law["mean_annual_loss"],
                        math.inf if pml_rp == "inf" else pml_rp, law["shape"], law["message"]]
                       + (law["oep"] or [None] * len(RETURN_PERIODS)))


def write_tables(output_dir, content):
    write_csv(table_path(output_dir, DECISION_LOBS_TABLE), LOB_COLUMNS, lob_rows(content))
    write_csv(table_path(output_dir, DECISION_LAWS_TABLE), LAW_COLUMNS, law_rows(content))


def write_proposed_inputs(output_dir, inputs_dir, perils, advices):
    """proposed_inputs/<peril folder>/Distributions_LoB.csv: the law proposed for each scenario LoB (the
    current law when none is proposed, empty when there is none: the model run then asks for one)."""
    written = []
    for name, advice in advices.items():
        peril = perils[name][0]
        rows = [(lob.name, _law_name(lob.proposed_law or lob.current_law) or "")
                for lob in advice.lobs.values() if not lob.custom]
        if not rows:
            continue
        try:
            folder = Path(peril.folder).resolve().relative_to(Path(inputs_dir).resolve()).as_posix()
        except ValueError:
            folder = name
        target = Path(output_dir) / PROPOSED_INPUTS_DIR / (folder if folder != "." else name) / DISTRIBUTIONS_FILE
        written.append(write_csv(target, ["LoBName", "Distribution"], rows))
    return written


# ------------------------------------------------------------------------------- workbook

def _sheet_table(ws, first_row, header, rows, formats):
    for column, name in enumerate(header, start=1):
        cell = ws.cell(row=first_row, column=column, value=name)
        cell.font, cell.fill = HEADER_FONT, HEADER_FILL
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    count = 0
    for count, values in enumerate(rows, start=1):
        for column, value in enumerate(values, start=1):
            if isinstance(value, float) and not math.isfinite(value):
                value = "never" if value > 0 else None
            cell = ws.cell(row=first_row + count, column=column, value=value)
            if formats.get(header[column - 1]) and isinstance(value, (int, float)):
                cell.number_format = formats[header[column - 1]]
    ws.freeze_panes = ws.cell(row=first_row + 1, column=4)
    ws.auto_filter.ref = f"A{first_row}:{get_column_letter(len(header))}{first_row + count}"
    for column, name in enumerate(header, start=1):
        ws.column_dimensions[get_column_letter(column)].width = 14 if column > 3 else 28


def write_workbook(path, content):
    """Write the Decision Helper workbook."""
    workbook = Workbook()
    readme = workbook.active
    readme.title = "Read me"
    readme.column_dimensions["B"].width = 120
    row = 2
    readme.cell(row=row, column=2, value=content["title"]).font = Font(bold=True, size=13)
    row += 1
    readme.cell(row=row, column=2, value=f"Run {content['run_name']} - {content['date']} - model v{content['version']}"
                ).font = NOTE_FONT
    for title, lines in (("Default choice rule (when you do not know how to choose)", content["default_rule"]),
                         ("Method", content["method"]), ("How to use it", content["how_to"]),
                         ("Sheets", ["LoBs: one row per LoB, current and proposed law, spread between the laws at "
                                     f"RP {content['key_rp']} and {content['tail_rp']}, flags (see the warnings of "
                                     "logs/input_checks.csv for their message).",
                                     "Laws: one row per LoB and law: fitted, reproduces the scenarios, mean event "
                                     "loss capped at the PML, mean annual loss, return period at which the PML is "
                                     "reached, GPD shape xi, OEP loss at the return periods of the reports."])):
        row += 2
        readme.cell(row=row, column=2, value=title).font = Font(bold=True)
        for line in lines:
            row += 1
            cell = readme.cell(row=row, column=2, value="- " + line)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    formats = {f"spread_rp_{KEY_RETURN_PERIOD}": RATIO, f"spread_rp_{TAIL_RETURN_PERIOD}": RATIO,
               "mean_event_loss": AMOUNT, "mean_annual_loss": AMOUNT, "pml_return_period": "#,##0.0",
               "gpd_shape": "0.000", "frequency": "0.0000", "events_per_exceedance_loss_1": "0.0",
               "events_per_exceedance_loss_2": "0.0", **{f"oep_{rp}": AMOUNT for rp in RETURN_PERIODS}}
    _sheet_table(workbook.create_sheet("LoBs"), 1, LOB_COLUMNS, list(lob_rows(content)), formats)
    _sheet_table(workbook.create_sheet("Laws"), 1, LAW_COLUMNS, list(law_rows(content)), formats)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    return path


# ------------------------------------------------------------------------------- page

def write_page(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    html = (template("decision_helper.js").replace("__TITLE__", content["title"].replace("<", "&lt;"))
            .replace("__DATA__", _json(content)))
    path.write_text(html, encoding="utf-8")
    return path
