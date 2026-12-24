"""Large comparison of the severity calibration between the R tool and Python, with an Excel report.

Runs the fitting functions of the R tool (2-fit_scenarios_poisson.R, 2-fit_scenarios_negbin.R)
and of multiline.severity.fitting on a grid of scenarios and frequencies: feasible scenarios
(closed forms) and scenarios the closed forms cannot reach (Nelder-Mead fallbacks),
Poisson and Negative Binomial, the four fitted laws.

For each fit the report gives the R and Python parameters and fitting errors, their gap,
the return periods at which the fitted law puts the two scenario losses (computed by
Python from each side's parameters) and a status:

    Identical, Equal within tolerance, Both fail (same failure in R and Python),
    R keeps an invalid law (Python reports the fit as failed), UNEXPLAINED.

The fits are compared with the Python port run exactly as R (as_r=True); the GPD fits that
Python changes on purpose (BUG-005) are reported with their effect in their own sheet.

Writes ../o_py_multiline_migration/parity/calibration_<timestamp>/calibration_r_vs_python.xlsx
Requires R (Rscript). Exit code 1 if any comparison is UNEXPLAINED.

Usage:
    python3 validation/parity/compare_calibration_with_r.py [--r-functions <R tool 02_functions folder>]
"""

import argparse
import itertools
import math
import os
import platform
import subprocess
import sys
import time
import warnings
from collections import Counter
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # validation/: folders of the repository
import paths  # noqa: E402
REPO_DIR = paths.REPO_DIR

from openpyxl import load_workbook  # noqa: E402
from openpyxl.styles import Alignment, Font, PatternFill  # noqa: E402
from openpyxl.utils import get_column_letter  # noqa: E402

from multiline import __version__  # noqa: E402
from multiline.common.model import Scenario, SeverityLaw  # noqa: E402
from multiline.frequency.laws import FrequencyModel, NEGATIVE_BINOMIAL, POISSON, minimum_return_period  # noqa: E402
from multiline.severity.fitting import (FIT_FUNCTIONS, FitError, _Table, _build_severity, fit_negbin_gpd,  # noqa: E402
                                        fitted_return_periods, reproduces_scenarios)

DEFAULT_R_FUNCTIONS = paths.R_FUNCTIONS_DIR
DEFAULT_OUTPUT = paths.OUTPUT_ROOT / "parity"

PARAMETER_REL_TOL = 1e-10
ERROR_TOL = 1e-8          # fitting error: |R - Python| <= 1e-8 x max(1, |R|)

FREQUENCIES = {
    "Poisson 0.01": (POISSON, 0.01, 0.01),
    "Poisson 0.05": (POISSON, 0.05, 0.05),
    "Poisson 0.25": (POISSON, 0.25, 0.25),
    "Poisson 1": (POISSON, 1.0, 1.0),
    "Poisson 4": (POISSON, 4.0, 4.0),
    "NegBin 0.02 / 0.03": (NEGATIVE_BINOMIAL, 0.02, 0.03),
    "NegBin 0.04 / 0.0566": (NEGATIVE_BINOMIAL, 0.04, 0.0566),
    "NegBin 0.3 / 0.6": (NEGATIVE_BINOMIAL, 0.3, 0.6),
    "NegBin 1 / 5": (NEGATIVE_BINOMIAL, 1.0, 5.0),
    "NegBin 3 / 10": (NEGATIVE_BINOMIAL, 3.0, 10.0),
}
THRESHOLD = 1e6
RP1 = [1.5, 2.0, 5.0, 20.0, 100.0, 250.0, 1000.0]
RP1_OVER_MINIMUM = [1.02, 1.1, 1.25]   # RP1 just above the smallest feasible return period
RP2_OVER_RP1 = [2.0, 5.0, 20.0]
LOSS1_OVER_THRESHOLD = [1.1, 2.0, 10.0, 100.0]
LOSS2_OVER_LOSS1 = [1.2, 3.0, 20.0]
PML_OVER_LOSS2 = [1.0, 10.0]

CATEGORIES = {
    "Identical": "same doubles in R and Python",
    "Equal within tolerance": f"parameters within {PARAMETER_REL_TOL:g} (relative) and fitting errors within "
                              f"{ERROR_TOL:g} x max(1, |R error|): last-digit differences of qnorm / pnorm / dnbinom "
                              "between R and scipy",
    "Both fail": "R stops with an error (the law is dropped from the R fits) and Python reports the same failure",
    "R keeps an invalid law": "R and Python find the same values, but they do not define a valid law (e.g. "
                              "sigma <= 0), or they give an infinite error and OEP losses away from the scenarios: "
                              "R keeps the law, Python reports the fit as failed",
    "Infeasible scenario (rejected by Python)": "RP1 or RP2 is below the smallest return period the LoB frequency "
                                                "allows: Python rejects the scenario before any fit (CHK-FEASIBILITY). "
                                                "R's Nelder-Mead wanders in a flat region where last-digit differences "
                                                "change its end point",
    "R rounding noise (Pareto RT, Loss2 = PML)": "a Pareto RT puts no probability beyond its PML, so a scenario "
                                                 "loss equal to the PML has an infinite return period: R's Negative "
                                                 "Binomial fit returns rounding noise (or stops); Python stops, as R "
                                                 "does with a Poisson frequency",
    "UNEXPLAINED": "any other difference: to investigate",
}
IMPACTS = {
    "Identical": "none",
    "Equal within tolerance": "none",
    "Both fail": "none (same behaviour)",
    "R keeps an invalid law": "if this law is chosen for a LoB, R simulates with a meaningless severity; "
                              "Python stops the peril with a message",
    "Infeasible scenario (rejected by Python)": "none on the Python results (the run stops with a message); R "
                                                "calibrated a law on a scenario it cannot reproduce",
    "R rounding noise (Pareto RT, Loss2 = PML)": "if this Pareto RT is chosen, R simulates with an arbitrary alpha",
    "UNEXPLAINED": "to investigate",
}
LAW_ORDER = [SeverityLaw.LOGNORMAL, SeverityLaw.WEIBULL, SeverityLaw.PARETO_RT, SeverityLaw.GPD]
PARAMETER_NAMES = {
    SeverityLaw.LOGNORMAL: ("meanlog", "sdlog"),
    SeverityLaw.WEIBULL: ("shape", "scale"),
    SeverityLaw.PARETO_RT: ("log alpha",),
    SeverityLaw.GPD: ("xi", "sigma"),
}


def hexs(value):
    return float(value).hex()


def unhex(text):
    return {"NA": math.nan, "Inf": math.inf, "-Inf": -math.inf, "": math.nan}.get(text) if text in (
        "NA", "Inf", "-Inf", "") else float.fromhex(text)


def frequency_model(kind, mean, variance):
    return FrequencyModel(kind, mean, variance)


def build_cases():
    rows = []
    for (name, spec), rp1, rp_ratio, l1, l2, pml in itertools.product(
            FREQUENCIES.items(), RP1 + [-k for k in RP1_OVER_MINIMUM], RP2_OVER_RP1, LOSS1_OVER_THRESHOLD,
            LOSS2_OVER_LOSS1, PML_OVER_LOSS2):
        if rp1 < 0:   # multiple of the smallest feasible return period of the frequency
            rp1 = -rp1 * minimum_return_period(frequency_model(*spec))
        loss1 = THRESHOLD * l1
        loss2 = loss1 * l2
        rows.append({"id": f"C{len(rows) + 1:05d}", "frequency case": name, "threshold": THRESHOLD, "rp1": rp1,
                     "loss1": loss1, "rp2": rp1 * rp_ratio, "loss2": loss2, "pml": loss2 * pml})
    return pd.DataFrame(rows)


def exchange_frame(cases):
    """Cases as passed to R: frequency parameters and amounts in hexadecimal notation."""
    frequencies = {name: frequency_model(*spec) for name, spec in FREQUENCIES.items()}
    exchange = pd.DataFrame({
        "id": cases["id"],
        "frequency case": cases["frequency case"],
        "mean": [hexs(frequencies[n].mean) for n in cases["frequency case"]],
        "variance": [hexs(frequencies[n].variance) for n in cases["frequency case"]],
        "frequency": [("Poisson" if frequencies[n].distribution == POISSON else "NegBin") for n in cases["frequency case"]],
        "lambda": [hexs(frequencies[n].mean) for n in cases["frequency case"]],
        "r": [hexs(frequencies[n].r) if frequencies[n].distribution == NEGATIVE_BINOMIAL else ""
              for n in cases["frequency case"]],
        "p": [hexs(frequencies[n].p) if frequencies[n].distribution == NEGATIVE_BINOMIAL else ""
              for n in cases["frequency case"]],
        **{column: cases[column].map(hexs) for column in ("threshold", "rp1", "loss1", "rp2", "loss2", "pml")},
    })
    return exchange


def python_fit(law, scenario, frequency, as_r=True):
    """(status, values, method or message) of the Python port; as_r=True reproduces R (no BUG-005 fix)."""
    table = _Table(scenario)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            if law is SeverityLaw.GPD and frequency.distribution == NEGATIVE_BINOMIAL:
                values, method = fit_negbin_gpd(table, frequency, as_r=as_r)
            else:
                values, method = FIT_FUNCTIONS[frequency.distribution][law](table, frequency)
    except FitError as error:
        return "ERROR", [], str(error)
    return "OK", [float(v) for v in values], method


def validity(law, values, scenario, frequency):
    """(law, None) if the values define a valid law that Python keeps, else (law or None, reason)."""
    try:
        severity = _build_severity(law, values, scenario)
    except ValueError as error:
        return None, str(error)
    if not math.isfinite(values[-1]) and not reproduces_scenarios(frequency, severity, scenario):
        return severity, "infinite fitting error"
    return severity, None


def rel_gap(a, b):
    if a == b or (math.isnan(a) and math.isnan(b)):
        return 0.0
    return abs(a - b) / max(abs(b), 1e-300)


def compare(cases, r_fits):
    frequencies = {name: frequency_model(*spec) for name, spec in FREQUENCIES.items()}
    cases = cases.set_index("id")
    rows, corrections = [], []
    for record in r_fits.itertuples(index=False):
        case = cases.loc[record.id]
        frequency = frequencies[case["frequency case"]]
        scenario = Scenario(case.threshold, case.rp1, case.loss1, case.rp2, case.loss2, case.pml)
        law = SeverityLaw(record.law)
        names = PARAMETER_NAMES[law]
        status, values, method = python_fit(law, scenario, frequency)
        feasible = min(case.rp1, case.rp2) > minimum_return_period(frequency)
        row = {"id": record.id, "frequency case": case["frequency case"], "law": law.value,
               "RP1": case.rp1, "Loss1": case.loss1, "RP2": case.rp2, "Loss2": case.loss2, "PML": case.pml,
               "feasible scenario": "yes" if feasible else "no",
               "method": method if status == "OK" else "", "R status": record.status, "Python status": status}
        r_values = [unhex(v) for v in (record.v1, record.v2, record.v3) if v != ""]
        for index, name in enumerate(names):
            row[f"R {name}"] = r_values[index] if record.status == "OK" else None
            row[f"Python {name}"] = values[index] if status == "OK" else None
        row["R error"] = r_values[-1] if record.status == "OK" else None
        row["Python error"] = values[-1] if status == "OK" else None
        row["max parameter gap (relative)"] = None
        row["error gap"] = None
        row["R message"] = record.message
        row["Python message"] = "" if status == "OK" else method

        if record.status != status:
            row["status"] = "UNEXPLAINED"
        elif status == "ERROR":
            row["status"] = "Both fail"
        else:
            gap = max(rel_gap(p, r) for p, r in zip(values[:-1], r_values[:-1]))
            error_gap = abs(values[-1] - r_values[-1]) if math.isfinite(r_values[-1]) else (
                0.0 if values[-1] == r_values[-1] else math.inf)
            row["max parameter gap (relative)"] = gap
            row["error gap"] = error_gap
            same = all(p == r for p, r in zip(values, r_values))
            close = gap <= PARAMETER_REL_TOL and error_gap <= ERROR_TOL * max(1.0, abs(r_values[-1]))
            severity, invalid = validity(law, values, scenario, frequency)
            if not (same or close):
                row["status"] = "UNEXPLAINED"
            elif invalid:
                row["status"] = "R keeps an invalid law"
                row["Python message"] = invalid
            else:
                row["status"] = "Identical" if same else "Equal within tolerance"
            if severity is not None and invalid is None:
                rp1, rp2 = fitted_return_periods(frequency, severity, [case.loss1, case.loss2])
                row["fitted RP1"], row["fitted RP2"] = rp1, rp2
        if row["status"] == "UNEXPLAINED":
            if not feasible:
                row["status"] = "Infeasible scenario (rejected by Python)"
            elif law is SeverityLaw.PARETO_RT and case.loss2 >= case.pml and status == "ERROR":
                row["status"] = "R rounding noise (Pareto RT, Loss2 = PML)"
        rows.append(row)

        if law is SeverityLaw.GPD and frequency.distribution == NEGATIVE_BINOMIAL and status == "OK":
            fixed_status, fixed, fixed_method = python_fit(law, scenario, frequency, as_r=False)
            if fixed_status != status or fixed != values:
                entry = {"id": record.id, "frequency case": case["frequency case"], "feasible scenario": row[
                    "feasible scenario"], "correction": "BUG-005",
                         "RP1": case.rp1, "Loss1": case.loss1, "RP2": case.rp2, "Loss2": case.loss2,
                         "R xi": values[0], "R sigma": values[1], "R error": values[-1]}
                severity, invalid = validity(law, values, scenario, frequency)
                if invalid is None:
                    entry["R fitted RP1"], entry["R fitted RP2"] = fitted_return_periods(
                        frequency, severity, [case.loss1, case.loss2])
                if fixed_status == "OK":
                    entry.update({"Python xi": fixed[0], "Python sigma": fixed[1], "Python error": fixed[-1]})
                    severity, invalid = validity(law, fixed, scenario, frequency)
                    if invalid is None:
                        entry["Python fitted RP1"], entry["Python fitted RP2"] = fitted_return_periods(
                            frequency, severity, [case.loss1, case.loss2])
                    entry["effect"] = ("same error" if abs(fixed[-1] - values[-1]) <= ERROR_TOL * max(1, abs(values[-1]))
                                       else "Python better" if fixed[-1] < values[-1] else "R better")
                else:
                    entry["effect"] = f"Python fails: {fixed_method}"
                corrections.append(entry)
    return pd.DataFrame(rows), pd.DataFrame(corrections)


# ------------------------------------------------------------------------------------ Excel

HEADER_FILL = PatternFill("solid", fgColor="00008F")
FILLS = {"Identical": "C6EFCE", "Equal within tolerance": "C6EFCE", "UNEXPLAINED": "FFC7CE"}


def summary_frame(table):
    rows = []
    for (frequency, law, method), part in table.assign(
            family=table["frequency case"].str.split(" ").str[0]).groupby(["family", "law", "method"], sort=False):
        counts = Counter(part["status"])
        rows.append({"frequency": frequency, "law": law, "method": method or "(fit failed)",
                     "fits": len(part), **{name: counts.get(name, 0) for name in CATEGORIES},
                     "max parameter gap (relative)": part["max parameter gap (relative)"].max(),
                     "max error gap": part["error gap"].max()})
    return pd.DataFrame(rows)


def write_excel(path, table, corrections, cases, meta):
    counts = Counter(table["status"])
    unexplained = counts.get("UNEXPLAINED", 0)
    verdict = ("Every fit is identical, equal within tolerance or explained." if unexplained == 0
               else f"{unexplained} UNEXPLAINED difference(s): to investigate.")
    method = pd.DataFrame({"item": list(meta) + ["Verdict"], "value": list(meta.values()) + [verdict]})
    categories = pd.DataFrame([{"status": name, "fits": counts.get(name, 0), "explanation": text,
                                "impact on the R results": IMPACTS[name]} for name, text in CATEGORIES.items()])
    effect = (corrections.groupby(["correction", "feasible scenario", "effect"]).size().reset_index(name="fits")
              if len(corrections) else pd.DataFrame({"correction": [], "feasible scenario": [], "effect": [], "fits": []}))
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        method.to_excel(writer, sheet_name="Summary", index=False, startrow=2)
        summary_frame(table).to_excel(writer, sheet_name="Summary", index=False, startrow=len(method) + 6)
        categories.to_excel(writer, sheet_name="Status definitions", index=False)
        table.to_excel(writer, sheet_name="Fits", index=False)
        effect.to_excel(writer, sheet_name="Python corrections", index=False)
        corrections.to_excel(writer, sheet_name="Python corrections", index=False, startrow=len(effect) + 3)
        cases.to_excel(writer, sheet_name="Cases", index=False)
    workbook = load_workbook(path)
    for sheet in workbook.worksheets:
        header_rows = {"Summary": [3, len(method) + 7], "Python corrections": [1, len(effect) + 4]}.get(sheet.title, [1])
        for header_row in header_rows:
            for cell in sheet[header_row]:
                if cell.value is not None:
                    cell.font = Font(bold=True, color="FFFFFF")
                    cell.fill = HEADER_FILL
                    cell.alignment = Alignment(wrap_text=True, vertical="center")
        for column in range(1, sheet.max_column + 1):
            width = max(len(str(sheet.cell(row, column).value or "")) for row in range(1, min(sheet.max_row, 200) + 1))
            sheet.column_dimensions[get_column_letter(column)].width = min(max(10, width + 2), 60)
        if sheet.title not in ("Summary", "Python corrections"):
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
        headers = {cell.value: cell.column for cell in sheet[header_rows[-1]] if cell.value}
        if "status" in headers:
            for row in range(header_rows[-1] + 1, sheet.max_row + 1):
                cell = sheet.cell(row, headers["status"])
                if cell.value:
                    cell.fill = PatternFill("solid", fgColor=FILLS.get(cell.value, "FFEB9C"))
        if "UNEXPLAINED" in headers:
            for row in range(header_rows[-1] + 1, sheet.max_row + 1):
                cell = sheet.cell(row, headers["UNEXPLAINED"])
                cell.fill = PatternFill("solid", fgColor="C6EFCE" if not cell.value else "FFC7CE")
    summary = workbook["Summary"]
    summary["A1"] = "Severity calibration: R tool vs Python migration"
    summary["A1"].font = Font(bold=True, size=14, color="00008F")
    summary.column_dimensions["B"].width = 90
    workbook.save(path)


# ------------------------------------------------------------------------------------ main

def run_comparison(r_functions=DEFAULT_R_FUNCTIONS, output=DEFAULT_OUTPUT):
    """Run the comparison. Returns (Excel path, {status: count})."""
    started = datetime.now()
    work = Path(output) / f"calibration_{started:%Y%m%d_%H%M%S}"
    work.mkdir(parents=True, exist_ok=True)
    cases = build_cases()
    exchange_frame(cases).to_csv(work / "cases.csv", index=False)
    print(f"{len(cases)} scenario cases x 4 laws = {4 * len(cases):,} fits")

    print("Running R ...")
    r_version = subprocess.run(["Rscript", "--version"], capture_output=True, text=True)
    r_version = (r_version.stderr or r_version.stdout).strip()
    start = time.perf_counter()
    subprocess.run(["Rscript", str(paths.PARITY_DIR / "r_eval_calibration.R"), str(r_functions), str(work)], check=True)
    r_seconds = time.perf_counter() - start
    r_fits = pd.read_csv(work / "r_fits.csv", dtype=str, keep_default_na=False)

    print("Running Python and comparing ...")
    start = time.perf_counter()
    table, corrections = compare(cases, r_fits)
    python_seconds = time.perf_counter() - start
    meta = {
        "Date": f"{started:%Y-%m-%d %H:%M}",
        "Python tool": f"multiline {__version__} (multiline.severity.fitting, multiline.severity.optimizer)",
        "R tool": f"{os.path.relpath(Path(r_functions) / '2-fit_scenarios_poisson.R', REPO_DIR)}, {os.path.relpath(Path(r_functions) / '2-fit_scenarios_negbin.R', REPO_DIR)}",
        "R version": r_version,
        "Python version": f"{platform.python_version()}, numpy {np.__version__}",
        "Grid": f"{len(FREQUENCIES)} frequencies x RP1 {RP1} x RP2/RP1 {RP2_OVER_RP1} x Loss1/threshold "
                f"{LOSS1_OVER_THRESHOLD} x Loss2/Loss1 {LOSS2_OVER_LOSS1} x PML/Loss2 {PML_OVER_LOSS2}; "
                f"threshold {THRESHOLD:g}",
        "Fits": f"{len(table):,} ({len(cases)} scenario cases x 4 laws); R {r_seconds:.0f} s, Python {python_seconds:.0f} s",
        "Tolerances": f"parameters: relative {PARAMETER_REL_TOL:g}; fitting error: {ERROR_TOL:g} x max(1, |R error|)",
        "Exchange": "numbers passed to R and read back in hexadecimal notation (exact doubles)",
        "Fitted RP1 / RP2": "return periods at which the fitted law puts Loss1 and Loss2 (Python OEP from the "
                            "fitted parameters): equal to RP1 / RP2 when the fit reproduces the scenarios",
        "Python corrections": "the fits are compared with the Python port run exactly as R; the Negative "
                              "Binomial GPD fallbacks that Python starts differently on purpose (BUG-005) are "
                              "listed with their effect in sheet Python corrections",
        "Regenerate": "python3 validation/parity/compare_calibration_with_r.py",
    }
    path = work / "calibration_r_vs_python.xlsx"
    write_excel(path, table, corrections, cases, meta)
    counts = Counter(table["status"])
    print("\nStatus counts:")
    for name in CATEGORIES:
        if counts.get(name):
            print(f"  {name:<28} {counts[name]:>7,}")
    if len(corrections):
        print("Python corrections (fits differing from R on purpose):")
        print(corrections.groupby(["correction", "feasible scenario", "effect"]).size().to_string())
    print(f"\nExcel report: {path}")
    return path, dict(counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--r-functions", type=Path, default=DEFAULT_R_FUNCTIONS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    _, counts = run_comparison(args.r_functions, args.output)
    return 1 if counts.get("UNEXPLAINED") else 0


if __name__ == "__main__":
    sys.exit(main())
