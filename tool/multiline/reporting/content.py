"""Content of the run report: one plain dictionary per peril, shared by the HTML report
(multiline.reporting.html) and the Excel report of each peril (multiline.reporting.excel).

The dictionaries hold only numbers, strings and lists (JSON-ready): the reports are
written once every peril is done, after the simulations have been released.

Replaces the R Result Report (P_Ren<year>_<peril>_<entity>_S6_M_ManMade_Result_Report.xlsx):
same content (inputs, fitted severities, AEP / OEP summary at R's return periods,
STEC per LoB, backtests), without the raw data sheets.
"""

import math
import re
from datetime import datetime
from pathlib import Path

import numpy as np

from multiline import __version__
from multiline.common.model import SIMULATION_SEED
from multiline.downsizing.backtest import CATFILE_RETURN_PERIODS
from multiline.frequency.laws import minimum_return_period, peril_frequency, thin
from multiline.inputs.checks import catfile_name, peril_status
from multiline.reporting.tables import chart_return_periods
from multiline.reporting.yoy_tables import yoy_report
from multiline.yoy.steps import REPORTED_RETURN_PERIODS
from multiline.severity.laws import Custom
from multiline.severity.oep import oep_loss
from multiline.simulation.losses import CURVE_RETURN_PERIODS, TOTAL

# Return periods of the summary table: "Summary AOP OEP" sheet of the R Result Report
SUMMARY_RETURN_PERIODS = [2, 3, 5, 7, 10, 11, 13, 14, 17, 20, 25, 33, 50, 100, 111, 125, 143, 167, 200, 250, 333, 500,
                          1000, 2000]
KEY_RETURN_PERIOD = 200
CURVE_KEYS = ("AEP", "OEP", "TVaR_AEP", "TVaR_OEP")     # curves of the reports: losses and TVaR at each return period
CALIBRATION_POINTS = 160         # return periods drawn on the calibration charts
CALIBRATION_MAX_RP = 2000        # as R trace.fitted.models
LIMITATIONS_FILE = Path(__file__).resolve().parents[2] / "docs" / "limitations.md"


def _number(value):
    """JSON-ready float: None for NaN / infinite."""
    if value is None:
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _numbers(values):
    return [_number(value) for value in np.asarray(values, dtype=float).ravel()]


def _index(return_periods, wanted):
    position = {float(rp): i for i, rp in enumerate(return_periods)}
    return [position[float(rp)] for rp in wanted]


def _path(value):
    return None if value is None else str(value)


def describe_issue(issue):
    return {"severity": issue.severity, "code": issue.code, "file": issue.file, "location": issue.location,
            "message": issue.message, "hint": issue.hint}


def _inputs(peril):
    parameters = peril.parameters
    return {
        "entity": parameters.entity, "entity_code": parameters.entity_code,
        "peril": parameters.peril, "peril_code": parameters.peril_code,
        "zone": parameters.zone, "zone_code": parameters.zone_code,
        "currency": parameters.currency, "currency_code": parameters.currency_code,
        "amount_unit": parameters.amount_unit, "target_year": parameters.target_year,
        "frequency_mean": parameters.frequency_mean, "frequency_variance": parameters.frequency_variance,
        "first_event_id": parameters.first_event_id, "last_event_id": parameters.last_event_id,
        "catfile": catfile_name(parameters),
    }


def _lob_report(lob_inputs, lob_calibration, full_oep, full_columns):
    """Inputs, fitted laws and calibration chart of one LoB."""
    report = {
        "name": lob_inputs.name,
        "law": lob_calibration.chosen_law.value,
        "custom": lob_inputs.is_custom,
        "miss_factor": lob_inputs.miss_factor,
        "threshold": _number(lob_inputs.threshold),
        "pml": _number(lob_inputs.pml),
        "frequency_mean": _number(lob_calibration.frequency.mean),
        "minimum_return_period": _number(minimum_return_period(lob_calibration.frequency)),
        "scenarios": [],
        "parameters": {},
        "remetrica": {},
        "fits": [],
    }
    if not lob_inputs.is_custom:
        scenario = lob_inputs.scenario
        report["scenarios"] = [[scenario.return_period_1, scenario.loss_1], [scenario.return_period_2, scenario.loss_2]]
    severity = lob_calibration.severity
    if severity is not None:
        if isinstance(severity, Custom):
            report["table"] = {"percentile": _numbers(severity.percentiles), "loss": _numbers(severity.losses)}
        else:
            report["parameters"] = {k: _number(v) for k, v in severity.parameters().items()}
            report["remetrica"] = {"distribution": severity.remetrica_name,
                                   **{k: _number(v) for k, v in severity.remetrica_parameters().items()}}
    for law, fit in lob_calibration.fits.items():
        report["fits"].append({"law": law.value, "chosen": law is lob_calibration.chosen_law, "ok": fit.ok,
                               "error": _number(fit.rounded_error) if fit.ok else None, "method": fit.method,
                               "message": fit.message})

    # calibration chart: exact OEP of every fitted law (R trace.fitted.models), scenarios, simulated OEP
    start = max(1.0, report["minimum_return_period"] or 1.0) * 1.0001
    return_periods = np.geomspace(start, CALIBRATION_MAX_RP, CALIBRATION_POINTS)
    frequency, pml = lob_calibration.frequency, lob_inputs.pml
    if lob_calibration.fits:
        severities = {law.value: fit.severity for law, fit in lob_calibration.fits.items() if fit.ok}
    else:
        severities = {lob_calibration.chosen_law.value: severity} if severity is not None else {}
    laws = {law: _numbers(oep_loss(frequency, law_severity, return_periods, pml))
            for law, law_severity in severities.items()}
    simulated_rps = [rp for rp in chart_return_periods() if rp >= start]
    column = full_columns.index(lob_inputs.name)
    simulated = full_oep[_index(CURVE_RETURN_PERIODS, simulated_rps), column]
    report["chart"] = {"return_periods": _numbers(return_periods), "laws": laws,
                       "simulated_return_periods": simulated_rps, "simulated": _numbers(simulated)}
    # values of the chart at the return periods of the reports, exact (not read on the grid of the chart)
    at = [rp for rp in REPORTED_RETURN_PERIODS if rp >= start]
    report["chart_values"] = {
        "return_periods": at,
        "laws": {law: _numbers(oep_loss(frequency, law_severity, np.asarray(at, dtype=float), pml))
                 for law, law_severity in severities.items()},
        "simulated": _numbers(full_oep[_index(CURVE_RETURN_PERIODS, at), column])}
    return report


def build_peril_report(name, peril, log, calibration=None, details=None, simulated_years=None):
    """Report content of one peril (any status: perils in error carry their issues only)."""
    details = details or {}
    report = {"name": name, "status": peril_status(peril, log),
              "issues": [describe_issue(issue) for issue in log.issues]}
    if peril is None:
        return report
    report["inputs"] = _inputs(peril)
    report["lob_order"] = peril.catfile_lob_names
    frequency = peril_frequency(peril.parameters.frequency_mean, peril.parameters.frequency_variance)
    report["lob_inputs"] = [{"name": lob.name, "law": lob.severity_law.value, "custom": lob.is_custom,
                             "miss_factor": lob.miss_factor,
                             "frequency": _number(thin(frequency, lob.miss_factor).mean),
                             "threshold": _number(lob.threshold),
                             "pml": _number(lob.pml),
                             "rp1": None if lob.is_custom else lob.scenario.return_period_1,
                             "loss1": None if lob.is_custom else lob.scenario.loss_1,
                             "rp2": None if lob.is_custom else lob.scenario.return_period_2,
                             "loss2": None if lob.is_custom else lob.scenario.loss_2}
                            for lob in (peril.lobs[name] for name in peril.catfile_lob_names)]
    order = peril.catfile_lob_names
    report["correlation"] = {"names": order,
                             "input": [[_number(peril.correlation.loc[a, b]) for b in order] for a in order]}
    if calibration is not None:
        frequency = calibration.frequency
        report["frequency"] = {"distribution": frequency.distribution, "mean": frequency.mean,
                               "variance": frequency.variance}
    figures = details.get("figures")
    if figures is None:
        return report

    report["simulated_years"] = simulated_years
    report["events"] = details.get("events")
    report["catfile_events"] = details.get("catfile_events")
    columns = figures.catfile_columns
    report["columns"] = columns
    full = {**figures.full_in_catfile_order(),
            **{f"TVaR_{curve}": values for curve, values in figures.full_in_catfile_order(figures.full_tvar).items()}}
    down = {**figures.catfile_curves, **{f"TVaR_{curve}": values for curve, values in figures.catfile_tvar.items()}}
    summary_full = _index(CURVE_RETURN_PERIODS, SUMMARY_RETURN_PERIODS)
    summary_down = _index(CATFILE_RETURN_PERIODS, SUMMARY_RETURN_PERIODS)
    chart_rps = chart_return_periods()
    chart_full = _index(CURVE_RETURN_PERIODS, chart_rps)
    chart_down = _index(CATFILE_RETURN_PERIODS, chart_rps)
    report["summary_return_periods"] = SUMMARY_RETURN_PERIODS
    report["chart_return_periods"] = chart_rps
    report["summary"], report["curves"] = {}, {}
    for position, column in enumerate(columns):
        report["summary"][column] = {f"{curve}_{kind}": _numbers(values[rows, position])
                                     for curve in CURVE_KEYS
                                     for kind, values, rows in (("catfile", down[curve], summary_down),
                                                                ("full", full[curve], summary_full))}
        report["curves"][column] = {f"{curve}_{kind}": _numbers(values[rows, position])
                                    for curve in CURVE_KEYS
                                    for kind, values, rows in (("catfile", down[curve], chart_down),
                                                               ("full", full[curve], chart_full))}
    key_row = _index(CATFILE_RETURN_PERIODS, [KEY_RETURN_PERIOD])[0]
    mean, aep_200, stec_value = figures.catfile_stec[TOTAL]
    report["key"] = {"stec": stec_value, "aep_200": aep_200, "mean": mean,
                     "oep_200": float(down["OEP"][key_row, 0]), "tvar_aep_200": float(down["TVaR_AEP"][key_row, 0]),
                     "tvar_oep_200": float(down["TVaR_OEP"][key_row, 0])}
    tvar = figures.tvar_200()
    report["stec"] = [{"column": column, "catfile": _numbers(figures.catfile_stec[column]),
                       "full": _numbers(figures.full_stec[column]),
                       "tvar": [tvar[column]["catfile"], tvar[column]["full"]]} for column in columns]

    simulated = figures.normal_correlation
    names = figures.full_columns[1:]
    report["correlation"]["simulated"] = [[_number(simulated[names.index(a), names.index(b)]) for b in order]
                                          for a in order]
    report["lobs"] = [_lob_report(peril.lobs[lob], calibration.lobs[lob], figures.full_curves["OEP"],
                                  figures.full_columns) for lob in order]
    report["backtest"] = [{"lob": row.lob, "check": row.kind, "return_period": _number(row.return_period),
                           "target": _number(row.target_loss), "exact": _number(row.exact_loss),
                           "simulated": _number(row.simulated_loss), "gap": _number(row.gap),
                           "z": _number(row.z_score), "band_low": _number(row.band_low),
                           "band_high": _number(row.band_high), "precision": _number(row.precision)}
                          for row in details.get("backtest", [])]
    report["downsizing"] = [{"column": row.column, "curve": row.curve, "statistic": row.statistic,
                             "full": _number(row.full_size), "catfile": _number(row.catfile), "gap": _number(row.gap)}
                            for row in figures.downsizing]
    return report


def read_limitations(path=LIMITATIONS_FILE):
    """[{topic, limitation, consequence}] from docs/limitations.md (empty if the file is missing)."""
    path = Path(path)
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if not line.startswith("|") or len(cells) < 3 or cells[0] in ("Topic", "") or set(cells[0]) <= {"-"}:
            continue
        clean = [re.sub(r"`([^`]*)`", r"\1", re.sub(r"\*\*([^*]*)\*\*", r"\1", cell)) for cell in cells]
        rows.append({"topic": clean[0], "limitation": clean[1], "consequence": clean[2]})
    return rows


def peril_yoy_report(result, log):
    """Content of the YoY tab of a peril: yoy_outputs.yoy_report, and the year-on-year issues of the
    peril; without result (analysis not done) the issues only."""
    content = yoy_report(result) if result is not None else {"steps": []}
    content["issues"] = [describe_issue(issue) for issue in log.issues]
    return content


def build_run_report(settings, inputs_dir, output_dir, run_log, peril_reports, started=None, previous_year=None):
    """Report content of the run. previous_year (PreviousYearInputs): its run issues are shown with
    those of the run."""
    started = started or datetime.now()
    issues = list(run_log.issues) + (list(previous_year.run_log.issues) if previous_year is not None else [])
    return {
        "title": "Man-made multiline model - run report",
        "version": __version__,
        "run_name": settings.run_name,
        "date": f"{started:%Y-%m-%d %H:%M}",
        "inputs_dir": str(inputs_dir),
        "output_dir": str(output_dir),
        "settings": {"simulated_years": settings.simulated_years, "catfile_years": settings.catfile_years,
                     "seed": SIMULATION_SEED,
                     "full_size_catfile": settings.full_size_catfile, "source": settings.source,
                     "previous_year_inputs": _path(settings.previous_year_inputs),
                     "previous_year_outputs": _path(settings.previous_year_outputs)},
        "report_return_periods": list(REPORTED_RETURN_PERIODS),
        "run_issues": [describe_issue(issue) for issue in issues],
        "perils": peril_reports,
        "limitations": read_limitations(),
    }
