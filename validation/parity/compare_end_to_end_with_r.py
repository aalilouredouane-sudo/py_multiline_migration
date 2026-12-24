"""End-to-end comparison of the R tool and the Python tool on the same inputs, with an Excel report.

Final parity session of the migration: for every R reference run (validation/parity/run_r_reference.py,
kept outside the repository: the 3 test cases and the real example granularity1), the whole
Python tool is run on the same inputs (same settings: 1,000,000 simulated years, 50,000
catfile years) and its deliverables are compared with R's:

  * deterministic, compared exactly: frequency (Frequency.csv), ReMetrica severity
    parameters of every LoB (Severity_<LoB>.csv; R writes 15 significant digits), law of
    every LoB, catfile name (legal entity removed by decision), catfile columns and their
    order, model ID, first event ID and consecutive event IDs;
  * statistical (R and Python draw different random numbers, and R's seed differs from
    Python's): number of catfile events, mean annual loss, AEP at RP 200, OEP at RP 200 and
    STEC of the catfile (total and every LoB), simulated losses at the scenario return
    periods, simulated correlations. Each is a z-score; |z| <= 4.5 is Monte Carlo noise.

z-scores (two independent samples):
  * events: (n_py - n_R) / sqrt(n_py + n_R) (Poisson counts; conservative for a
    Negative Binomial frequency, whose counts vary more);
  * mean annual loss: (mean_py - mean_R) / sqrt(var_py / n + var_R / n), n = 50,000 catfile
    years (conservative for the total: the downsizing keeps years spread over the ranks
    of the total, so the catfile mean varies less than a 50,000-year sample);
  * AEP / OEP at RP 200: share of Python catfile years at or above R's value against
    1 / 200, sd sqrt(p (1 - p) (1 / n_py + 1 / n_R)); for the total AEP n = 1,000,000 on
    both sides (the catfile keeps the ranks of the 1,000,000-year total AEP, as PAR-006),
    else n = 50,000;
  * scenario losses: (Python - R) / (sqrt(2) x sd), sd from Python's 95 % Monte Carlo band;
  * correlations: Fisher transformation, sd sqrt(1 / (n_py - 3) + 1 / (n_R - 3)) with n the
    number of simulated events.
The STEC (AEP 200 - mean) is the difference of two compared quantities: it is reported
with its relative gap, and is "Within Monte Carlo noise" when both of its parts are.

Status: "Identical", "Equal within R's 15-digit text" (relative gap below 1e-13: R writes
15 significant digits), "Same by decision" (a documented migration decision), "Within Monte
Carlo noise" (|z| <= 4.5) or UNEXPLAINED; the tool exits with code 1 if any comparison is
UNEXPLAINED.

Usage:
    python3 validation/parity/compare_end_to_end_with_r.py [--output <folder>]
"""

import argparse
import io
import math
import os
import platform
import shutil
import sys
from collections import Counter
from contextlib import redirect_stderr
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

from converted_inputs import converted  # noqa: E402
from multiline import __version__  # noqa: E402
from multiline.inputs.csv_format import parse_number, read_csv_table  # noqa: E402
from multiline.run.orchestration import run  # noqa: E402

R_OUTPUT_ROOT = paths.OUTPUT_ROOT / "r_reference" / "calibration"
DEFAULT_OUTPUT = paths.OUTPUT_ROOT / "parity"
Z_BOUND = 4.5
FULL_YEARS = 1_000_000
CATFILE_YEARS = 50_000
KEY_RP = 200
TEXT_TOLERANCE = 1e-13          # R writes 15 significant digits
ID_COLUMNS = ("Model_ID", "Year", "EventID")

IDENTICAL, TEXT, DECISION, NOISE = ("Identical", "Equal within R's 15-digit text", "Same by decision",
                                    "Within Monte Carlo noise")
CATEGORIES = {
    IDENTICAL: "Python value equal to the R value (same number, same text).",
    TEXT: "Relative gap below 1e-13: R writes 15 significant digits in its CSV files, Python keeps 17.",
    DECISION: "Different on purpose: a migration decision documented in validation/docs/r_differences.md (e.g. no legal "
              "entity in the catfile name).",
    NOISE: f"Statistical comparison (R and Python draw different random numbers): |z| <= {Z_BOUND}, the gap is "
           "the size of the Monte Carlo noise of two independent simulations.",
    "UNEXPLAINED": "Difference with R beyond what the method allows: a defect to investigate.",
}


def row(case, peril, check, item, r_value, python_value, status, gap=None, z=None, note=""):
    return {"case": case, "peril": peril, "check": check, "item": item, "R": r_value, "Python": python_value,
            "relative gap": gap, "z-score": z, "status": status, "note": note}


def number(text, decimal):
    value = parse_number(text, decimal)
    if value is None:
        raise ValueError(f"not a number: {text!r}")
    return value


def read_table(path):
    """(DataFrame of strings, decimal mark) of a CSV file written by R or Python."""
    table, csv_format = read_csv_table(path)
    return table, csv_format.decimal


def exact_row(case, peril, check, item, r_value, python_value):
    if isinstance(r_value, str) or isinstance(python_value, str):
        status = IDENTICAL if str(r_value) == str(python_value) else "UNEXPLAINED"
        return row(case, peril, check, item, r_value, python_value, status)
    scale = max(abs(r_value), abs(python_value), 1e-300)
    gap = abs(python_value - r_value) / scale
    status = IDENTICAL if gap == 0 else TEXT if gap < TEXT_TOLERANCE else "UNEXPLAINED"
    return row(case, peril, check, item, r_value, python_value, status, gap=gap)


def z_row(case, peril, check, item, r_value, python_value, z, note=""):
    scale = max(abs(r_value), 1e-300)
    status = NOISE if abs(z) <= Z_BOUND else "UNEXPLAINED"
    return row(case, peril, check, item, r_value, python_value, status, gap=(python_value - r_value) / scale,
               z=z, note=note)


# ------------------------------------------------------------------------------- deterministic

def compare_frequency(case, peril, r_dir, py_dir):
    r_table, r_dec = read_table(r_dir / "1.Frequency" / "Frequency.csv")
    py = pd.read_csv(py_dir / "calibration" / "frequency.csv", float_precision="round_trip")
    rows = [exact_row(case, peril, "frequency", "distribution", r_table.iloc[0]["Distribution"],
                      py.iloc[0]["Distribution"])]
    for column in r_table.columns[1:]:
        rows.append(exact_row(case, peril, "frequency", column, number(r_table.iloc[0][column], r_dec),
                              float(py.iloc[0][column])))
    return rows


def compare_severities(case, peril, r_dir, py_dir, lob_names):
    rows = []
    for lob in lob_names:
        r_path = r_dir / "2.Severity" / f"Severity_{lob}.csv"
        py_path = py_dir / "calibration" / f"Severity_{lob}.csv"
        if not r_path.is_file() or not py_path.is_file():
            rows.append(row(case, peril, "severity", lob, r_path.is_file(), py_path.is_file(), "UNEXPLAINED",
                            note="Severity file missing on one side"))
            continue
        py_table, py_dec = read_table(py_path)
        if py_table.iloc[0]["Distribution"] == "Custom Distribution":
            # R: "Distribution filename" with an absolute path to one table file shared by every custom LoB
            r_text = r_path.read_text(encoding="utf-8", errors="replace").splitlines()[1]
            status = DECISION if r_text.startswith("Custom Distribution") else "UNEXPLAINED"
            rows.append(row(case, peril, "severity law", lob, "Custom Distribution (table file shared, absolute "
                            "path)", f"Custom Distribution ({py_table.iloc[0]['filename']})", status,
                            note="BUG-008: one table file per custom LoB, relative name; the table values are "
                                 "proven against the inputs by OUT-002 and BUG-008"))
            continue
        r_table, r_dec = read_table(r_path)
        rows.append(exact_row(case, peril, "severity law", lob, r_table.iloc[0]["Distribution"],
                              py_table.iloc[0]["Distribution"]))
        for column in r_table.columns[1:]:
            r_text, py_text = r_table.iloc[0][column], py_table.iloc[0].get(column)
            try:
                r_value, py_value = number(r_text, r_dec), number(py_text, py_dec)
            except (TypeError, ValueError):
                # custom LoB: the table file name (BUG-008: R wrote an absolute path)
                rows.append(row(case, peril, "severity parameter", f"{lob} {column}", r_text, py_text, DECISION,
                                note="custom table referenced by a relative file name (BUG-008)"))
                continue
            rows.append(exact_row(case, peril, "severity parameter", f"{lob} {column}", r_value, py_value))
    return rows


def read_catfile(path):
    frame = pd.read_csv(path, float_precision="round_trip")
    return frame, [column for column in frame.columns if column not in ID_COLUMNS]


def compare_catfile_format(case, peril, r_path, py_path, r_frame, py_frame, first_event_id):
    rows = []
    r_name, py_name = r_path.name, py_path.name
    without_legal_entity = "_".join(part for index, part in enumerate(r_name.split("_")) if index != 2)
    status = IDENTICAL if r_name == py_name else DECISION if without_legal_entity == py_name else "UNEXPLAINED"
    rows.append(row(case, peril, "catfile", "file name", r_name, py_name, status,
                    note="legal entity removed from the name (decision of 2026-12-20)" if status == DECISION else ""))
    rows.append(exact_row(case, peril, "catfile", "columns in order", ", ".join(r_frame.columns),
                          ", ".join(py_frame.columns)))
    rows.append(exact_row(case, peril, "catfile", "model ID", "; ".join(sorted(set(r_frame["Model_ID"]))),
                          "; ".join(sorted(set(py_frame["Model_ID"])))))
    rows.append(exact_row(case, peril, "catfile", "first event ID", int(r_frame["EventID"].iloc[0]),
                          int(py_frame["EventID"].iloc[0])))
    consecutive = bool((np.diff(py_frame["EventID"].to_numpy()) == 1).all())
    rows.append(row(case, peril, "catfile", "consecutive event IDs from the first event ID", first_event_id,
                    "yes" if consecutive else "no", IDENTICAL if consecutive else "UNEXPLAINED"))
    years_ok = py_frame["Year"].between(1, CATFILE_YEARS).all() and r_frame["Year"].between(1, CATFILE_YEARS).all()
    rows.append(row(case, peril, "catfile", f"years within 1..{CATFILE_YEARS:,}", "yes", "yes" if years_ok else "no",
                    IDENTICAL if years_ok else "UNEXPLAINED"))
    py_bytes = py_path.read_bytes()
    crlf = py_bytes.count(b"\n") == py_bytes.count(b"\r\n")
    rows.append(row(case, peril, "catfile", "line endings", "CRLF (R on Windows)", "CRLF" if crlf else "LF",
                    DECISION if crlf else "UNEXPLAINED",
                    note="R run here wrote LF; on the entities' Windows PCs R wrote CRLF (decision of 2026-12-22)"))
    return rows


# ------------------------------------------------------------------------------- statistical

def annual(frame, columns):
    """Annual AEP and OEP of the catfile years: {column: (aep, oep)} over CATFILE_YEARS years."""
    years = frame["Year"].to_numpy(np.int64) - 1
    curves = {}
    for column in columns:
        values = frame[column].to_numpy(float)
        aep = np.zeros(CATFILE_YEARS)
        oep = np.zeros(CATFILE_YEARS)
        np.add.at(aep, years, values)
        np.maximum.at(oep, years, values)
        curves[column] = aep, oep
    return curves


def quantile_200(values):
    """Loss reached once in 200 years: the 250th largest of 50,000 years (R quantile type 4)."""
    return float(np.quantile(values, 1 - 1 / KEY_RP, method="interpolated_inverted_cdf"))


def exceedance_z(python_values, r_level, n_python, n_r):
    p = 1 / KEY_RP
    # a level on a point mass (several years at the same loss, e.g. a LoB capped at its PML) is matched by any
    # probability between P(X > level) and P(X >= level): the share is taken as the nearest of the two to p
    at_or_above = np.count_nonzero(python_values >= r_level) / python_values.size
    above = np.count_nonzero(python_values > r_level) / python_values.size
    share = min(max(p, above), at_or_above)
    return (share - p) / math.sqrt(p * (1 - p) * (1 / n_python + 1 / n_r))


def compare_catfile_statistics(case, peril, r_frame, py_frame, columns):
    rows = []
    n_r, n_py = len(r_frame), len(py_frame)
    rows.append(z_row(case, peril, "catfile", "number of events", n_r, n_py, (n_py - n_r) / math.sqrt(n_py + n_r)))
    r_curves = annual(r_frame, columns + ["Total_Loss"])
    py_curves = annual(py_frame, columns + ["Total_Loss"])
    for column in ["Total_Loss", *columns]:
        r_aep, r_oep = r_curves[column]
        py_aep, py_oep = py_curves[column]
        error = math.sqrt(py_aep.var() / CATFILE_YEARS + r_aep.var() / CATFILE_YEARS)
        z_mean = (py_aep.mean() - r_aep.mean()) / error if error else 0.0
        rows.append(z_row(case, peril, "mean annual loss", column, r_aep.mean(), py_aep.mean(), z_mean))
        n_aep = FULL_YEARS if column == "Total_Loss" else CATFILE_YEARS
        r_aep200, py_aep200 = quantile_200(r_aep), quantile_200(py_aep)
        z_aep = exceedance_z(py_aep, r_aep200, n_aep, n_aep) if r_aep200 > 0 else 0.0
        rows.append(z_row(case, peril, "AEP 200", column, r_aep200, py_aep200, z_aep,
                          note="share of Python catfile years at or above R's AEP 200"))
        r_oep200, py_oep200 = quantile_200(r_oep), quantile_200(py_oep)
        z_oep = exceedance_z(py_oep, r_oep200, CATFILE_YEARS, CATFILE_YEARS) if r_oep200 > 0 else 0.0
        rows.append(z_row(case, peril, "OEP 200", column, r_oep200, py_oep200, z_oep,
                          note="share of Python catfile years at or above R's OEP 200"))
        r_stec, py_stec = r_aep200 - r_aep.mean(), py_aep200 - py_aep.mean()
        both = abs(z_mean) <= Z_BOUND and abs(z_aep) <= Z_BOUND
        rows.append(row(case, peril, "STEC", column, r_stec, py_stec, NOISE if both else "UNEXPLAINED",
                        gap=(py_stec - r_stec) / r_stec if r_stec else None,
                        note="AEP 200 - mean annual loss: noise when both parts are"))
    return rows


def compare_scenarios(case, peril, r_reporting, py_dir):
    r_files = list(r_reporting.glob("*Simulated RPs check.csv"))
    if not r_files:
        return []
    r_table, r_dec = read_table(r_files[0])
    py = pd.read_csv(py_dir / "backtests" / "scenarios.csv", float_precision="round_trip")
    rows = []
    for _, r_line in r_table.iterrows():
        lob = r_line["LoB"]
        for check, rp_column, target_column, simulated_column in (
                ("RP1", "RP1", "Loss_RP1", "Mod_Loss_RP1"), ("RP2", "RP2", "Loss_RP2", "Mod_Loss_RP2"),
                ("criterion", "RP_Criterion", "Loss_RP_Criterion", "Mod_Loss_RP_Criterion")):
            match = py[(py["lob"] == lob) & (py["check"] == check)]
            if match.empty:
                continue
            line = match.iloc[0]
            # R writes the losses in the input unit (e.g. millions): rescale with the scenario target
            scale = line["target_loss"] / number(r_line[target_column], r_dec)
            if str(r_line[simulated_column]).strip() in ("NA", "", "nan"):
                rp = number(r_line[rp_column], r_dec)
                rows.append(row(case, peril, "scenario backtest", f"{lob} {check} (RP {rp:g})", "NA",
                                float(line["simulated_loss"]), "Known R defect",
                                note="R gives no simulated loss above RP 1,000 (it interpolates between integer "
                                     "return periods of its 1-1,000 grid); Python takes the empirical quantile at "
                                     "the exact return period (validation/docs/r_differences.md)"))
                continue
            r_simulated = number(r_line[simulated_column], r_dec) * scale
            sd = (line["band_high_95"] - line["band_low_95"]) / (2 * 1.959963984540054)
            z = (line["simulated_loss"] - r_simulated) / (math.sqrt(2) * sd) if sd > 0 else 0.0
            rows.append(z_row(case, peril, "scenario backtest",
                              f"{lob} {check} (RP {number(r_line[rp_column], r_dec):g})", r_simulated,
                              float(line["simulated_loss"]), z, note="simulated loss at the scenario return period"))
    return rows


def compare_correlations(case, peril, r_reporting, py_dir, events_r, events_py):
    r_files = list(r_reporting.glob("*Simul. correl. check.csv"))
    if not r_files:
        return []
    r_table, r_dec = read_table(r_files[0])
    r_table = r_table.set_index(r_table.columns[0])
    py = pd.read_csv(py_dir / "backtests" / "correlations.csv", float_precision="round_trip")
    rows = []
    sd = math.sqrt(1 / (events_py - 3) + 1 / (events_r - 3))
    # R gives 100 %-correlated LoBs one variate (reduce_correlation_matrix): its check keeps one of them
    twins = {}
    for _, line in py[py["input"] == 1].iterrows():
        for lob, other in ((line["lob_1"], line["lob_2"]), (line["lob_2"], line["lob_1"])):
            if lob not in r_table.index and other in r_table.index:
                twins[lob] = other

    def in_r(lob):
        return twins.get(lob, lob)

    for _, line in py.iterrows():
        py_value = float(line["simulated"])
        lob_1, lob_2 = in_r(line["lob_1"]), in_r(line["lob_2"])
        if (lob_1, lob_2) != (line["lob_1"], line["lob_2"]) and lob_1 != lob_2 \
                and lob_1 in r_table.index and lob_2 in r_table.columns:
            r_value = number(r_table.loc[lob_1, lob_2], r_dec)
            z = (math.atanh(py_value) - math.atanh(r_value)) / sd
            rows.append(z_row(case, peril, "simulated correlation", f"{line['lob_1']} / {line['lob_2']} "
                              f"(input {line['input']:g})", r_value, py_value, z,
                              note=f"R value of {lob_1} / {lob_2}: 100 % correlated LoBs share one variate in R"))
            continue
        if line["lob_1"] not in r_table.index or line["lob_2"] not in r_table.columns:
            expected = 1.0 if float(line["input"]) == 1 else None
            status = IDENTICAL if expected is not None and abs(py_value - 1) < 1e-12 else "UNEXPLAINED"
            rows.append(row(case, peril, "simulated correlation", f"{line['lob_1']} / {line['lob_2']} "
                            f"(input {line['input']:g})", expected, py_value, status,
                            note="100 % correlated LoBs share one variate in R (reduced matrix): expected 1"))
            continue
        r_value = number(r_table.loc[line["lob_1"], line["lob_2"]], r_dec)
        if abs(r_value) >= 1 or abs(py_value) >= 1:
            rows.append(exact_row(case, peril, "simulated correlation", f"{line['lob_1']} / {line['lob_2']}",
                                  r_value, py_value))
            continue
        z = (math.atanh(py_value) - math.atanh(r_value)) / sd
        rows.append(z_row(case, peril, "simulated correlation", f"{line['lob_1']} / {line['lob_2']} "
                          f"(input {line['input']:g})", r_value, py_value, z,
                          note="normal-scale correlation of the simulated events (Fisher z)"))
    return rows


# ------------------------------------------------------------------------------- one case

def run_python(case_dir, output):
    """Whole Python tool on the inputs of an R reference run, converted once to the current format
    (tool/convert_r_inputs.py) as an entity does (console output kept out of the way)."""
    with redirect_stderr(io.StringIO()):
        exit_code = run(converted(case_dir / "inputs"), output_dir=output)
    return exit_code


def compare_case(case_dir, work):
    case = case_dir.name
    output = work / "python_runs" / case
    exit_code = run_python(case_dir, output)
    rows = [row(case, "-", "run", "Python exit code", 0, exit_code,
                IDENTICAL if exit_code == 0 else "UNEXPLAINED", note="R run completed (validation/parity/run_r_reference.py)")]
    summary = pd.read_excel(output / "summary.xlsx", sheet_name="Perils").set_index("peril")
    for r_peril_dir in sorted(path for path in (case_dir / "outputs").iterdir() if (path / "Central").is_dir()):
        peril = r_peril_dir.name
        print(f"- {case}/{peril}")
        r_dir = r_peril_dir / "Central" / "Outputs"
        py_dir = output / peril
        r_catfiles = list((r_dir / "3.Reporting" / "Remetrica").glob("*.csv"))
        py_catfiles = [path for path in (py_dir / "catfile").glob("*.csv") if "fullsize" not in path.name]
        if len(r_catfiles) != 1 or len(py_catfiles) != 1:
            rows.append(row(case, peril, "catfile", "catfile written", len(r_catfiles), len(py_catfiles),
                            "UNEXPLAINED"))
            continue
        r_frame, columns = read_catfile(r_catfiles[0])
        py_frame, py_columns = read_catfile(py_catfiles[0])
        lob_names = [column for column in columns if column != "Total_Loss"]
        rows += compare_frequency(case, peril, r_dir, py_dir)
        rows += compare_severities(case, peril, r_dir, py_dir, lob_names)
        rows += compare_catfile_format(case, peril, r_catfiles[0], py_catfiles[0], r_frame, py_frame,
                                       int(py_frame["EventID"].iloc[0]))
        if "Total_Loss" not in r_frame.columns:
            r_frame = r_frame.assign(Total_Loss=r_frame[lob_names].sum(axis=1))
        if "Total_Loss" not in py_frame.columns:
            py_frame = py_frame.assign(Total_Loss=py_frame[lob_names].sum(axis=1))
        rows += compare_catfile_statistics(case, peril, r_frame, py_frame, lob_names)
        rows += compare_scenarios(case, peril, r_dir / "3.Reporting", py_dir)
        events_py = int(summary.loc[peril, "simulated events"])
        events_r = events_py  # same frequency and number of years: the counts differ by noise only
        rows += compare_correlations(case, peril, r_dir / "3.Reporting", py_dir, events_r, events_py)
    return rows


# ------------------------------------------------------------------------------- report

def write_excel(path, table, meta):
    counts = Counter(table["status"])
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        pd.DataFrame(list(meta.items()), columns=["item", "value"]).to_excel(writer, sheet_name="Summary",
                                                                            index=False, startrow=2)
        kinds = table.groupby(["check", "status"]).size().unstack(fill_value=0).reset_index()
        kinds.to_excel(writer, sheet_name="Summary", index=False, startrow=len(meta) + 5)
        pd.DataFrame([{"status": name, "comparisons": counts.get(name, 0), "explanation": text}
                      for name, text in CATEGORIES.items()]).to_excel(writer, sheet_name="Status definitions",
                                                                      index=False)
        table.to_excel(writer, sheet_name="Comparisons", index=False)
    workbook = load_workbook(path)
    header_fill = PatternFill("solid", fgColor="00008F")
    fills = {IDENTICAL: "C6EFCE", TEXT: "DDEBF7", DECISION: "E2EFDA", NOISE: "FFF2CC", "UNEXPLAINED": "FFC7CE"}
    for sheet in workbook.worksheets:
        for header_row in {"Summary": [3, len(meta) + 6]}.get(sheet.title, [1]):
            for cell in sheet[header_row]:
                if cell.value is not None:
                    cell.font = Font(bold=True, color="FFFFFF")
                    cell.fill = header_fill
        for column in range(1, sheet.max_column + 1):
            sheet.column_dimensions[get_column_letter(column)].width = 22
        if sheet.title in ("Comparisons", "Status definitions"):
            status_column = [cell.value for cell in sheet[1]].index("status") + 1
            for line in range(2, sheet.max_row + 1):
                cell = sheet.cell(line, status_column)
                if cell.value in fills:
                    cell.fill = PatternFill("solid", fgColor=fills[cell.value])
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
    workbook["Summary"]["A1"] = "End to end: R tool vs Python tool on the same inputs (final parity session)"
    workbook["Summary"]["A1"].font = Font(bold=True, size=14, color="00008F")
    workbook["Summary"].column_dimensions["B"].width = 110
    for line in workbook["Summary"].iter_rows(min_row=4, max_row=len(meta) + 3):
        line[1].alignment = Alignment(wrap_text=True, vertical="top")
    comparisons = workbook["Comparisons"]
    comparisons.column_dimensions["D"].width = 45
    comparisons.column_dimensions["J"].width = 60
    workbook["Status definitions"].column_dimensions["C"].width = 110
    workbook.save(path)


def run_comparison(output=DEFAULT_OUTPUT):
    """Run the comparison. Returns (Excel path, {status: count})."""
    started = datetime.now()
    work = Path(output) / f"end_to_end_{started:%Y%m%d_%H%M%S}"
    work.mkdir(parents=True, exist_ok=True)
    cases = sorted(path for path in R_OUTPUT_ROOT.iterdir() if (path / "outputs").is_dir() and (path / "inputs").is_dir())
    if not cases:
        raise SystemExit(f"No R reference run found in {R_OUTPUT_ROOT}: run validation/parity/run_r_reference.py first")
    rows = []
    for case_dir in cases:
        rows += compare_case(case_dir, work)
    # the Python runs are only the material of the comparison (reproducible, with local paths in their logs):
    # remove them, after checking that the folder is the one this run created
    python_runs = (work / "python_runs").resolve()
    if python_runs.parent == work.resolve() and python_runs.is_dir():
        shutil.rmtree(python_runs)
    table = pd.DataFrame(rows)
    counts = Counter(table["status"])
    meta = {
        "Date": f"{started:%Y-%m-%d %H:%M}",
        "Python tool": f"multiline {__version__}: the whole tool (multiline.run.orchestration.run) on the inputs of each R run",
        "R tool": "PS6_multiline_main_eframe_Local.R and 02_functions, unchanged (paths patched by "
                  "validation/parity/run_r_reference.py)",
        "Cases": f"{', '.join(path.name for path in cases)} (R runs in "
                 f"{os.path.relpath(R_OUTPUT_ROOT, REPO_DIR)}; the real example granularity1 when it was run)",
        "Settings": f"{FULL_YEARS:,} simulated years, {CATFILE_YEARS:,} catfile years (the R settings of the inputs)",
        "Python version": f"{platform.python_version()}, numpy {np.__version__}",
        "Method": "Deterministic deliverables compared exactly (frequency, ReMetrica severity parameters, laws, "
                  "catfile name, columns, model ID, event IDs). Random deliverables compared statistically with "
                  f"z-scores of two independent samples, |z| <= {Z_BOUND} (catfile events, mean annual loss, AEP and "
                  "OEP at RP 200 and STEC of the total and every LoB, scenario losses, simulated correlations). "
                  "See the tool docstring for the formulas.",
        "Comparisons": f"{len(table):,}",
        "Largest |z|": f"{table['z-score'].abs().max():.2f}" if table["z-score"].notna().any() else "-",
        "Result": f"UNEXPLAINED {counts.get('UNEXPLAINED', 0)}",
        "Regenerate": "python3 validation/parity/run_r_reference.py all (and an input folder for the real example), then "
                      "python3 validation/parity/compare_end_to_end_with_r.py",
    }
    path = work / "end_to_end_r_vs_python.xlsx"
    write_excel(path, table, meta)
    print("\nStatus counts:")
    for name in CATEGORIES:
        if counts.get(name):
            print(f"  {name:<36} {counts[name]:>6,}")
    print(f"Largest |z|: {meta['Largest |z|']}")
    print(f"\nExcel report: {path}")
    return path, dict(counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    _, counts = run_comparison(args.output)
    return 1 if counts.get("UNEXPLAINED") else 0


if __name__ == "__main__":
    sys.exit(main())
