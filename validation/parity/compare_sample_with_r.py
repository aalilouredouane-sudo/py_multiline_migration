"""Compare the R tool and the Python tool on the perils of a sample input folder (no AoC / YoY).

    python validation/parity/compare_sample_with_r.py <input_folder> --peril "AXA France/Marine" [--peril ...]
    python validation/parity/compare_sample_with_r.py <input_folder> --all

The input folder is in the Python format (parameters.xlsx + one folder per peril, e.g. the
folder written by validation/generators/generate_sample_inputs.py). For each peril:

  1. R inputs: the peril CSV files are copied unchanged and its row of parameters.xlsx is
     written as a legacy user_choice_parameters.xlsx (the format R reads), AoC off;
  2. R run: the legacy R tool, unchanged (paths patched as validation/parity/run_r_reference.py does);
  3. Python run: the whole Python tool on a copy of the input folder holding this peril only;
  4. comparisons, each with a status and an explanation:
       - inputs: the R copy (as R reads it), converted with the conversion tool, and the Python
         format read to the same values; R's copy of its inputs is byte-identical to the inputs;
       - R vs Python, deterministic (exact): frequency, law and ReMetrica parameters of
         every LoB, fitting error of every law, catfile name, columns, model and event IDs;
       - R vs Python, random (z-scores of two independent simulations, |z| <= 4.5): catfile
         events, mean, AEP / OEP 200 and STEC of the total and every LoB, simulated scenario
         losses, simulated correlations, OEP of the full simulation, AEP and mean of the full
         simulation (downsizing check), figures published in R's Result Report;
       - coherence of each tool's own outputs: published figures recomputed from the
         catfile, losses within [threshold, PML], hit rate of each LoB against its miss
         factor, number of events against the frequency, catfile against full simulation,
         fitted laws reproducing their scenarios, snapshot of the inputs;
       - STEC reconciliation: R published -> R recomputed -> Python recomputed -> Python
         published, total and every LoB.

Outputs: ../o_py_multiline_migration/sample_parity/<date_time>/
    sample_parity.xlsx           Summary, Gaps (everything that is not identical), Reconciliation,
                                 Comparisons (all), Status definitions
    <peril>/r/ and <peril>/python/   the two runs (kept: they are the evidence of the comparison)

Statuses: Identical, Equal within R's 15-digit text, Equal within R's rounding, Same by decision,
Known R defect, Within Monte Carlo noise, Consistent, UNEXPLAINED (exit code 1 if any).
"""

import argparse
import io
import math
import shutil
import subprocess
import sys
import time
from collections import Counter
from contextlib import redirect_stderr
from datetime import datetime
from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # validation/: folders of the repository
import paths  # noqa: E402
REPO = paths.REPO_DIR

import compare_end_to_end_with_r as e2e  # noqa: E402
from converted_inputs import converted  # noqa: E402
from run_r_reference import ENTRY_SCRIPTS, patch_script  # noqa: E402

from multiline.common.issues import IssueLog  # noqa: E402
from multiline.common.referential import LEGACY_ALIASES  # noqa: E402
from multiline.frequency.laws import peril_frequency, thin  # noqa: E402
from multiline.inputs.csv_format import read_csv_table  # noqa: E402
from multiline.inputs.parameters import (FOLDER_KEY, PARAMETERS_FILE, PERIL_PARAMETER_SPECS,  # noqa: E402
                                         build_parameters_workbook, read_parameters_workbook)
from multiline.inputs.reading import load_peril  # noqa: E402
from multiline.run.orchestration import run as run_python_tool  # noqa: E402
from multiline.severity.fitting import calibrate_peril  # noqa: E402
from multiline.severity.oep import oep_return_period  # noqa: E402

OUTPUT_ROOT = paths.OUTPUT_ROOT / "sample_parity"
LEGACY_TEMPLATE = paths.TEST_DATA_DIR / "user_choice_parameters_template.xlsx"
Z_BOUND = e2e.Z_BOUND
KEY_RP = 200
FULL_RPS = (10, 50, 100, 200, 500, 1000)

IDENTICAL, TEXT, DECISION, NOISE = e2e.IDENTICAL, e2e.TEXT, e2e.DECISION, e2e.NOISE
ROUNDED = "Equal within R's rounding"
R_DEFECT = "Known R defect"
CONSISTENT = "Consistent"
UNEXPLAINED = "UNEXPLAINED"
STATUSES = {
    IDENTICAL: "Same value, same text.",
    TEXT: "Relative gap below 1e-13: R writes 15 significant digits, Python 17.",
    ROUNDED: "R writes this value rounded (e.g. 2 decimals); Python's value rounds to R's.",
    DECISION: "Different on purpose: a migration decision documented in validation/docs/r_differences.md.",
    R_DEFECT: "R is wrong here: a defect documented in validation/docs/r_bugs.md, fixed in Python.",
    NOISE: f"R and Python draw different random numbers: |z| <= {Z_BOUND}, the gap is the Monte Carlo noise of "
           "two independent simulations.",
    CONSISTENT: "Internal check of one tool's outputs (one output recomputed from another, or against its inputs).",
    UNEXPLAINED: "A gap the method does not explain: a defect to investigate.",
}
SEVERITY_ORDER = {UNEXPLAINED: 0, R_DEFECT: 1, DECISION: 2, NOISE: 3, ROUNDED: 4, TEXT: 5, CONSISTENT: 6, IDENTICAL: 7}

# Python names -> names of the legacy R tool (R does not know the perils added by the migration)
R_PERIL_NAMES = {"Health": "Health-PA-WC", "Terrorism": "Terror"}
R_KNOWN_PERILS = {"Marine", "Aviation", "Construction", "Health-PA-WC", "Nuclear", "Other", "Conflagration", "Terror"}
CSV_STYLE_LABELS = {(",", "."): "English (comma separator and dot decimal)",
                    (";", ","): "French (semicolon separator and comma decimal)",
                    (";", "."): "German (semicolon separator and dot decimal)"}
R_LAW_NAMES = {"Lognormale": "Lognormal", "Weibull": "Weibull", "Generalized Pareto": "Generalized Pareto",
               "Pareto Right Truncated": "Pareto Right Truncated"}


def row(section, peril, check, item, r_value, python_value, status, gap=None, z=None, note=""):
    return {"peril": peril, "section": section, "check": check, "item": item, "R": r_value,
            "Python": python_value, "relative gap": gap, "z-score": z, "status": status, "explanation": note}


def relative_gap(a, b):
    scale = max(abs(a), abs(b))
    return 0.0 if scale == 0 else (b - a) / scale


def exact(section, peril, check, item, r_value, python_value, tolerance=e2e.TEXT_TOLERANCE, note=""):
    if isinstance(r_value, str) or isinstance(python_value, str):
        status = IDENTICAL if str(r_value) == str(python_value) else UNEXPLAINED
        return row(section, peril, check, item, r_value, python_value, status, note=note)
    gap = relative_gap(r_value, python_value)
    status = IDENTICAL if gap == 0 else TEXT if abs(gap) < tolerance else UNEXPLAINED
    return row(section, peril, check, item, r_value, python_value, status, gap=gap, note=note)


def consistent(section, peril, check, item, expected, actual, ok, note=""):
    gap = relative_gap(expected, actual) if all(isinstance(v, (int, float)) for v in (expected, actual)) else None
    return row(section, peril, check, item, expected, actual, CONSISTENT if ok else UNEXPLAINED, gap=gap, note=note)


def z_status(section, peril, check, item, r_value, python_value, z, note=""):
    return row(section, peril, check, item, r_value, python_value, NOISE if abs(z) <= Z_BOUND else UNEXPLAINED,
               gap=relative_gap(r_value, python_value), z=z, note=note)


def adopt(rows, section):
    """Rows of compare_end_to_end_with_r in the layout of this tool."""
    return [row(section, r["peril"], r["check"], r["item"], r["R"], r["Python"],
                UNEXPLAINED if r["status"] == "UNEXPLAINED" else r["status"], r["relative gap"], r["z-score"],
                r["note"]) for r in rows]


def nth_largest_rp(values, rp, years):
    """Loss reached once in rp years on `years` years: the ceiling(years / rp)-th largest (R and Python)."""
    ordered = np.sort(np.asarray(values, float))[::-1]
    return float(ordered[math.ceil(years / rp) - 1])


# ------------------------------------------------------------------------------- inputs for R

def r_peril_name(peril):
    name = R_PERIL_NAMES.get(peril, peril)
    return name if name in R_KNOWN_PERILS else "Other"


def expected_hit_share(inputs, lob):
    """Share of the catfile events hitting a LoB: (1 - m) / (1 - product of the miss factors of all the LoBs).

    Each event hits each LoB independently with probability 1 - miss factor; an event hitting no LoB has a zero
    total and is not written to the catfile, so the share is conditional on at least one LoB hit.
    """
    all_miss = math.prod(other.miss_factor for other in inputs.lobs.values())
    return (1 - lob.miss_factor) / (1 - all_miss)


def naming_decision(line):
    """Catfile names differing only by codes R cannot give (unknown peril -> Other / OTH, AXA XL -> XLC)."""
    if line["item"] != "file name" or line["status"] != UNEXPLAINED:
        return line
    r_parts = [part for index, part in enumerate(str(line["R"]).split("_")) if index != 2]   # R's legal entity
    py_parts = str(line["Python"]).split("_")
    if len(r_parts) != len(py_parts):
        return line
    differ = {index for index, (r, p) in enumerate(zip(r_parts, py_parts)) if r != p}
    if not differ or not differ <= {1, 2}:                  # 1 = entity code, 2 = peril code
        return line
    line = dict(line, status=DECISION)
    line["explanation"] = ("legal entity removed from the name (decision of 2026-12-20); codes R cannot give: "
                           "R maps the perils it does not know (Cyber, Liability) to Other (OTH) and names AXA XL "
                           "XLC; the figures are compared at identical parameters")
    return line


def write_r_inputs(source_peril_dir, peril_row, run_values, target):
    """Legacy input folder of one peril: the CSV files unchanged + user_choice_parameters.xlsx."""
    shutil.copytree(source_peril_dir, target)
    _, csv_format = read_csv_table(target / "Multiline_miss_factors.csv")
    style = CSV_STYLE_LABELS[(csv_format.separator, csv_format.decimal)]
    values = {}
    for spec in PERIL_PARAMETER_SPECS:
        if spec.legacy_name and peril_row.get(spec.key) is not None:
            value = peril_row[spec.key]
            if spec.key == "currency":
                value = {v: k for k, v in LEGACY_ALIASES["currency"].items()}.get(value, value)
            if spec.key == "peril":
                value = r_peril_name(value)
            values[spec.legacy_name] = value
    values.update({"Input.format": style, "Output.format": style, "DateFormat": "dd/mm/YYYY - Europe",
                   "AoC_bool": "No", "SubEntity": "NonUS", "full_graphical_analysis": "Yes",
                   "simulation_size": int(run_values["simulated_years"]),
                   "simulation_catfile": int(run_values["catfile_years"])})
    path = target / "user_choice" / "user_choice_parameters.xlsx"
    path.parent.mkdir(parents=True)
    shutil.copy(LEGACY_TEMPLATE, path)
    workbook = openpyxl.load_workbook(path)
    sheet = workbook.worksheets[0]
    for line in sheet.iter_rows(min_row=2, max_col=2):
        if line[0].value in values:
            line[1].value = values.pop(line[0].value)
    workbook.save(path)
    if values:
        raise RuntimeError(f"legacy template has no row for {sorted(values)}")
    return target


def run_r(legacy_peril_dir, work):
    """Run the R tool on one legacy peril folder; returns (ok, seconds, R output folder of the peril)."""
    entry = ENTRY_SCRIPTS["calibration"]
    inputs_dir, outputs_dir = work / "inputs", work / "outputs"
    outputs_dir.mkdir(parents=True)
    script = work / "run_patched.R"
    script.write_text(patch_script(entry.read_text(encoding="utf-8"), inputs_dir, outputs_dir,
                                   entry.parent / "02_functions"), encoding="utf-8")
    start = time.time()
    with (work / "run.log").open("w", encoding="utf-8") as log:
        proc = subprocess.run(["Rscript", str(script)], cwd=work, stdout=log, stderr=subprocess.STDOUT)
    return proc.returncode == 0, time.time() - start, outputs_dir / legacy_peril_dir.name / "Central" / "Outputs"


def run_python(source_dir, folder, peril_row, run_values, work):
    """Run the whole Python tool on a copy of the input folder holding this peril only."""
    inputs = work / "inputs"
    shutil.copytree(source_dir / folder, inputs / folder)
    run = {key: value for key, value in run_values.items() if value is not None}
    build_parameters_workbook(inputs / PARAMETERS_FILE, run, [{k: v for k, v in peril_row.items() if v is not None}])
    output = work / "outputs"
    start = time.time()
    with redirect_stderr(io.StringIO()):
        exit_code = run_python_tool(inputs, output_dir=output)
    return exit_code, time.time() - start, inputs, output


# ------------------------------------------------------------------------------- comparisons

def compare_inputs(peril, legacy_dir, python_inputs, folder, r_out):
    section = "1. Inputs"
    rows = []
    r_converted = converted(legacy_dir)          # the tool reads the current format only
    legacy, legacy_log = load_peril(r_converted, r_converted)
    new, new_log = load_peril(python_inputs / folder, python_inputs)
    if legacy is None or new is None:
        return [row(section, peril, "read", "both formats readable", "readable", "error", UNEXPLAINED,
                    note=f"legacy: {legacy_log.codes()} / Python format: {new_log.codes()}")]
    p_old, p_new = legacy.parameters, new.parameters
    for field in ("entity", "zone", "currency", "amount_unit", "target_year", "frequency_mean",
                  "frequency_variance", "first_event_id", "last_event_id"):
        a, b = getattr(p_old, field), getattr(p_new, field)
        rows.append(row(section, peril, "parameters: legacy (R) vs parameters.xlsx (Python)", field, a, b,
                        IDENTICAL if a == b else UNEXPLAINED))
    rows.append(row(section, peril, "parameters: legacy (R) vs parameters.xlsx (Python)", "peril", p_old.peril,
                    p_new.peril, IDENTICAL if p_old.peril == p_new.peril else DECISION,
                    note="" if p_old.peril == p_new.peril else "R does not know this peril name: written for R as "
                    f"'{r_peril_name(p_new.peril)}' (peril list revised by the migration, 2026-12-20)"))
    same_lobs = list(legacy.lobs) == list(new.lobs)
    rows.append(row(section, peril, "LoBs", "names", len(legacy.lobs), len(new.lobs),
                    IDENTICAL if same_lobs else UNEXPLAINED))
    for name, lob in new.lobs.items():
        old = legacy.lobs.get(name)
        same = old is not None and old.miss_factor == lob.miss_factor and old.severity_law == lob.severity_law \
            and old.scenario == lob.scenario and (lob.custom_losses is None or np.array_equal(old.custom_losses,
                                                                                               lob.custom_losses))
        rows.append(row(section, peril, "LoB inputs (miss factor, law, scenario or table)", name, "legacy copy",
                        "Python format", IDENTICAL if same else UNEXPLAINED))
    same_corr = legacy.correlation.equals(new.correlation)
    rows.append(row(section, peril, "correlation matrix", f"{len(new.lobs)} x {len(new.lobs)}", "legacy copy",
                    "Python format", IDENTICAL if same_corr else UNEXPLAINED))
    # R's own copy of the inputs (Central/Inputs) against the inputs it was given
    r_inputs = r_out.parent / "Inputs"
    for path in sorted(r_inputs.glob("*.csv")):
        original = legacy_dir / path.name
        same = original.is_file() and original.read_bytes() == path.read_bytes()
        rows.append(consistent(section, peril, "R copy of its inputs (Central/Inputs)", path.name, "input file",
                               "byte-identical" if same else "different", same,
                               note="" if same else "R rewrites the file (format of its CSV writer)"))
    return rows


def compare_fitting_errors(peril, r_out, py_dir):
    section = "2. Calibration"
    rows = []
    py = pd.read_csv(py_dir / "calibration" / "fitting_errors.csv", float_precision="round_trip")
    for path in sorted((r_out / "2.Severity").glob("fitting_errors_*.csv")):
        lob = path.stem[len("fitting_errors_"):]
        table, decimal = e2e.read_table(path)
        for _, line in table.iterrows():
            law = R_LAW_NAMES.get(str(line.iloc[0]).split(" - ", 1)[-1].strip())
            match = py[(py["lob"] == lob) & (py["law"] == law)]
            text = str(line.iloc[1])
            if match.empty:
                rows.append(row(section, peril, "fitting error", f"{lob} {law}", text, None, UNEXPLAINED,
                                note="law missing in fitting_errors.csv"))
                continue
            value = match.iloc[0]["fitting_error"]
            try:
                r_value = e2e.number(text, decimal)
            except ValueError:
                ok = pd.isna(value) or match.iloc[0]["status"] != "ok"
                rows.append(row(section, peril, "fitting error", f"{lob} {law}", text, match.iloc[0]["status"],
                                DECISION if ok else UNEXPLAINED, note="fit not available on one side"))
                continue
            decimals = len(text.split(decimal)[1]) if decimal in text else 0
            if r_value == value:
                status = IDENTICAL
            elif abs(round(float(value), decimals) - r_value) <= 0.51 * 10 ** -decimals:
                status = ROUNDED
            else:
                status = UNEXPLAINED
            rows.append(row(section, peril, "fitting error", f"{lob} {law}", r_value, float(value), status,
                            gap=relative_gap(r_value, float(value)),
                            note=f"R writes {decimals} decimals" if status == ROUNDED else ""))
    return rows


def python_curve(table, curve, column):
    part = table[table["curve"] == curve]
    return part["RP"].to_numpy(float), part[column].to_numpy(float)


def full_simulation_z(rps, losses, level, rp, years):
    """z of the Python full-simulation exceedance probability at R's level against 1 / rp.

    The curves hold every RP from 1 to 1000, then 2000: no interpolation is made across that last gap (a LoB capped at
    its PML climbs to the cap inside it, and a straight line in log-log there is meaningless). Above the RP 1000 loss,
    the curve is extended with its log-log slope between RP 900 and RP 1000.
    """
    fine = (losses > 0) & (rps <= 1000)
    if level <= 0 or fine.sum() < 2:
        return None
    x, y = np.log(rps[fine]), np.log(losses[fine])
    order = np.argsort(y)
    x, y = x[order], y[order]
    if math.log(level) <= y[-1]:
        log_rp = np.interp(math.log(level), y, x)
    else:
        at_900 = np.log(np.interp(900, rps[fine], losses[fine]))
        slope = (y[-1] - at_900) / (math.log(1000) - math.log(900))
        if slope <= 0:
            return None
        log_rp = math.log(1000) + (math.log(level) - y[-1]) / slope
    p = 1 / rp
    return (math.exp(-log_rp) - p) / math.sqrt(p * (1 - p) * 2 / years)


def exact_arbiter(section, peril, lob, column, rp, r_level, py_level, years):
    """OEP of a LoB at RP rp: exact probability of reaching each tool's level against 1 / rp."""
    p = 1 / rp
    sd = math.sqrt(p * (1 - p) / years)
    z_r = (1 / float(oep_return_period(lob.frequency, lob.severity, r_level)) - p) / sd
    z_py = (1 / float(oep_return_period(lob.frequency, lob.severity, py_level)) - p) / sd
    z = z_r if abs(z_r) >= abs(z_py) else z_py
    status = NOISE if max(abs(z_r), abs(z_py)) <= Z_BOUND else UNEXPLAINED
    return row(section, peril, "OEP full simulation", f"{column} RP {rp}", r_level, py_level, status,
               gap=relative_gap(r_level, py_level), z=z,
               note=f"exact model as arbiter: exact probability of reaching the level vs 1/{rp}, {years:,} years; "
                    f"z R {z_r:+.2f}, z Python {z_py:+.2f}")


def zero_boundary(section, peril, inputs, column, rp, r_level, py_level, years):
    """One tool gives 0 at a return period, the other a loss: the RP sits on the point mass at 0.

    The loss at RP rp is 0 exactly when the probability of a loss in the year is below 1 / rp. That probability is
    exact from the calibration (frequency thinned by the miss factor; for the total, by the product of all the miss
    factors): when it is within Monte Carlo noise of 1 / rp, either side of the boundary is legitimate.
    """
    params = inputs.parameters
    frequency = peril_frequency(params.frequency_mean, params.frequency_variance)
    miss = (math.prod(lob.miss_factor for lob in inputs.lobs.values()) if column == "Total_Loss"
            else inputs.lobs[column].miss_factor)
    p_loss = thin(frequency, miss).probability_of_at_least_one_event()
    p = 1 / rp
    z = (p_loss - p) / math.sqrt(p * (1 - p) * 2 / years)
    return row(section, peril, "OEP full simulation", f"{column} RP {rp}", r_level, py_level,
               NOISE if abs(z) <= Z_BOUND else UNEXPLAINED, z=z,
               note=f"one tool gives 0: exact probability of a loss in the year {p_loss:.5f} vs 1/{rp} = {p:.5f}, "
                    "the loss at this RP is on the boundary between 0 and the threshold")


def compare_full_simulation(peril, r_out, py_dir, years, inputs):
    """R's full-simulation OEP (every LoB and total) and AEP / mean of the total (downsizing check).

    For a LoB, the exact model is the arbiter: the exact probability of reaching R's level and the one of
    reaching Python's level are each compared with 1 / RP (one-sample z-scores). This holds wherever the curve
    is steep or has a kink (e.g. a custom table whose last segment jumps to the PML). The total has no exact
    OEP (copula): Python's curve is read at R's level (two-sample z-score).
    """
    calibration = calibrate_peril(inputs, IssueLog())
    section = "4. Backtests"
    rows = []
    py = pd.read_csv(py_dir / "backtests" / "aep_oep_full_size.csv", float_precision="round_trip")
    r_files = list((r_out / "3.Reporting").glob("*Full simulation size - AEP and OEP.csv"))
    if r_files:
        table, decimal = e2e.read_table(r_files[0])
        table = table.apply(lambda c: c.map(lambda v: e2e.number(v, decimal)))
        for column in table.columns[1:]:
            rps, losses = python_curve(py, "OEP", column)
            for rp in FULL_RPS:
                line = table[table["RP"] == rp]
                if line.empty:
                    continue
                level = float(line.iloc[0][column])
                z = full_simulation_z(rps, losses, level, rp, years)
                py_level = float(np.interp(rp, rps, losses))
                if level == py_level:
                    rows.append(row(section, peril, "OEP full simulation", f"{column} RP {rp}", level, py_level,
                                    IDENTICAL, note="same value" + (" (0)" if level == 0 else
                                                                    ": both on the LoB's PML cap, a point mass")))
                    continue
                if level == 0 or py_level == 0:
                    rows.append(zero_boundary(section, peril, inputs, column, rp, level, py_level, years))
                    continue
                if column in calibration.lobs:
                    rows.append(exact_arbiter(section, peril, calibration.lobs[column], column, rp, level, py_level,
                                              years))
                    continue
                if z is None:
                    rows.append(row(section, peril, "OEP full simulation", f"{column} RP {rp}", level, py_level,
                                    UNEXPLAINED))
                    continue
                rows.append(z_status(section, peril, "OEP full simulation", f"{column} RP {rp}", level, py_level, z,
                                     note=f"Python exceedance probability at R's level vs 1/{rp}, {years:,} years"))
    r_files = list((r_out / "3.Reporting").glob("*Catfile downsizing step - AEP check.csv"))
    downsizing = pd.read_csv(py_dir / "backtests" / "downsizing.csv", float_precision="round_trip")
    total = downsizing[(downsizing["column"] == "Total_Loss") & (downsizing["curve"] == "AEP")].set_index("statistic")
    if r_files:
        table, decimal = e2e.read_table(r_files[0])
        rps, losses = python_curve(py, "AEP", "Total_Loss")
        for _, line in table.iterrows():
            label = str(line["RP"])
            r_full = e2e.number(line["Total_Loss_AEP"], decimal) * 1e6        # R divides by 1e6 in this file
            r_catfile = e2e.number(line["Total_Loss_dwnzd_AEP"], decimal) * 1e6
            if label == "PP_mean":
                py_mean, py_sd = total.loc["mean", "full_size"], total.loc["standard deviation", "full_size"]
                r_sd = e2e.number(table[table["RP"] == "PP_sd"].iloc[0]["Total_Loss_AEP"], decimal) * 1e6
                z = (py_mean - r_full) / math.sqrt((py_sd ** 2 + r_sd ** 2) / years)
                rows.append(z_status(section, peril, "AEP full simulation (R downsizing check)", "Total mean",
                                     r_full, py_mean, z, note="mean annual loss of the full simulation"))
                rows += coherence_downsizing("R", peril, "mean", r_full, r_catfile)
                continue
            if label == "PP_sd" or not label.replace(".", "").isdigit():
                continue
            rp = float(label)
            if rp not in (10, 50, 100, 200, 500, 1000):
                continue
            z = full_simulation_z(rps, losses, r_full, rp, years)
            py_full = float(np.interp(rp, rps, losses))
            if z is not None:
                rows.append(z_status(section, peril, "AEP full simulation (R downsizing check)",
                                     f"Total RP {rp:g}", r_full, py_full, z,
                                     note=f"Python exceedance probability at R's level vs 1/{rp:g}"))
            rows += coherence_downsizing("R", peril, f"RP {rp:g}", r_full, r_catfile)
    for statistic in ("RP 10", "RP 50", "RP 100", "RP 200", "RP 500", "RP 1000", "mean"):
        if statistic in total.index:
            rows += coherence_downsizing("Python", peril, statistic, total.loc[statistic, "full_size"],
                                         total.loc[statistic, "catfile"])
    return rows


def coherence_downsizing(tool, peril, statistic, full, catfile):
    """The catfile keeps the ranks of the total AEP of the full simulation: same curve within 1 %."""
    gap = relative_gap(full, catfile)
    ok = abs(gap) <= 0.01 or (full == catfile == 0)
    return [row(f"6. Coherence {tool}", peril, "downsizing: catfile vs full simulation (total AEP)", statistic,
                full, catfile, CONSISTENT if ok else UNEXPLAINED, gap=gap,
                note="the catfile years are drawn by rank of the total AEP: its curve follows the full "
                     "simulation (gap expected well below 1 %)")]


def r_raw_data(r_out):
    """{label: value text} of the sheet Raw data of R's Result Report (the figures R publishes)."""
    paths = list((r_out / "3.Reporting").glob("*Result_Report.xlsx"))
    if not paths:
        return {}
    workbook = openpyxl.load_workbook(paths[0], read_only=True, data_only=True)
    sheet = workbook["Raw data"]
    sheet.reset_dimensions()
    values = {}
    for line in sheet.iter_rows(min_col=1, max_col=2, values_only=True):
        if line[0] is not None and line[0] not in values:
            values[line[0]] = line[1]
    workbook.close()
    return values


def catfile_figures(frame, columns, years):
    """{column: (mean, AEP 200, OEP 200, STEC)} of a catfile, as R and Python publish them."""
    index = frame["Year"].to_numpy(np.int64) - 1
    figures = {}
    for column in ["Total_Loss", *columns]:
        values = frame[column].to_numpy(float)
        aep, oep = np.zeros(years), np.zeros(years)
        np.add.at(aep, index, values)
        np.maximum.at(oep, index, values)
        mean, aep200 = float(aep.mean()), nth_largest_rp(aep, KEY_RP, years)
        figures[column] = (mean, aep200, nth_largest_rp(oep, KEY_RP, years), aep200 - mean)
    return figures


def compare_published(peril, raw, r_fig, py_fig, py_dir, summary_row):
    """R published (Raw data) = R recomputed; Python published = Python recomputed; R vs Python."""
    rows, reconciliation = [], []
    stec_csv = pd.read_csv(py_dir / "backtests" / "stec.csv", float_precision="round_trip").set_index("column")
    for column, (r_mean, r_aep, _, r_stec) in r_fig.items():
        key = "Total" if column == "Total_Loss" else column
        published = {name: raw.get(f"{key}_{label}") for name, label in
                     (("mean", "Mean"), ("AEP 200", "AEP 200"), ("STEC", "STEC"))}
        for name, recomputed in (("mean", r_mean), ("AEP 200", r_aep), ("STEC", r_stec)):
            text = published[name]
            if text is None:
                continue
            value = float(text)
            gap = relative_gap(recomputed, value)
            rows.append(row("6. Coherence R", peril, "Result Report (Raw data) vs R catfile", f"{column} {name}",
                            recomputed, value, CONSISTENT if abs(gap) < 1e-12 else UNEXPLAINED, gap=gap,
                            note="published figure recomputed from the ReMetrica catfile (R writes 15 digits)"))
        p_mean, p_aep, _, p_stec = py_fig[column]
        line = stec_csv.loc[column]
        for name, recomputed, published_value in (("mean", p_mean, line["catfile_mean"]),
                                                  ("AEP 200", p_aep, line["catfile_aep_200"]),
                                                  ("STEC", p_stec, line["catfile_stec"])):
            gap = relative_gap(recomputed, published_value)
            rows.append(row("6. Coherence Python", peril, "stec.csv vs Python catfile", f"{column} {name}",
                            recomputed, float(published_value), CONSISTENT if abs(gap) < 1e-9 else UNEXPLAINED,
                            gap=gap, note="published figure recomputed from the ReMetrica catfile (written with "
                                          "15 significant digits)"))
        r_published = float(published["STEC"]) if published["STEC"] is not None else None
        reconciliation.append({"peril": peril, "column": column, "R published (Result Report)": r_published,
                               "R recomputed from R catfile": r_stec, "Python recomputed from Python catfile": p_stec,
                               "Python published (stec.csv)": float(line["catfile_stec"]),
                               "R published - R recomputed": None if r_published is None else r_published - r_stec,
                               "Python - R (catfiles)": p_stec - r_stec,
                               "relative gap Python / R": relative_gap(r_stec, p_stec),
                               "Python published - Python recomputed": float(line["catfile_stec"]) - p_stec})
    for name, column, index in (("mean annual loss (catfile)", "mean annual loss (catfile)", 0),
                                ("AEP 200 (catfile)", "AEP 200 (catfile)", 1), ("STEC (catfile)", "STEC (catfile)", 3)):
        value, recomputed = float(summary_row[column]), py_fig["Total_Loss"][index]
        gap = relative_gap(recomputed, value)
        rows.append(row("6. Coherence Python", peril, "summary.xlsx vs Python catfile", name, recomputed, value,
                        CONSISTENT if abs(gap) < 1e-9 else UNEXPLAINED, gap=gap))
    return rows, reconciliation


def coherence_python(peril, inputs, py_inputs_dir, folder, py_dir, output, frame, columns, summary_row):
    section = "6. Coherence Python"
    rows = []
    params = inputs.parameters
    # snapshot of the inputs
    snapshot = output / "inputs_snapshot" / folder
    for path in sorted((py_inputs_dir / folder).glob("*.csv")):
        copy = snapshot / path.name
        same = copy.is_file() and copy.read_bytes() == path.read_bytes()
        rows.append(consistent(section, peril, "inputs_snapshot vs inputs", path.name, "input file",
                               "byte-identical" if same else "different", same))
    # events of the full simulation against the frequency (Negative Binomial: variance of the inputs)
    events, years = int(summary_row["simulated events"]), FULL_YEARS
    variance = max(params.frequency_variance, params.frequency_mean)
    z = (events / years - params.frequency_mean) / math.sqrt(variance / years)
    rows.append(row(section, peril, "simulated events vs frequency", "events per year", params.frequency_mean,
                    events / years, NOISE if abs(z) <= Z_BOUND else UNEXPLAINED,
                    gap=relative_gap(params.frequency_mean, events / years), z=z,
                    note=f"{events:,} events in {years:,} years"))
    rows.append(consistent(section, peril, "catfile vs summary.xlsx", "catfile events",
                           int(summary_row["catfile events"]), len(frame), int(summary_row["catfile events"]) == len(frame)))
    # every LoB: losses within [threshold, PML] (scenario) or the table range (custom); hit rate vs miss factor
    for name, lob in inputs.lobs.items():
        values = frame[name].to_numpy(float)
        hit = values[values > 0]
        if lob.scenario is not None:
            low, high = lob.scenario.threshold, lob.scenario.pml
        else:
            low, high = float(np.min(lob.custom_losses[lob.custom_losses > 0])), float(np.max(lob.custom_losses))
        within = bool(hit.size == 0 or (hit.min() >= low * (1 - 1e-12) and hit.max() <= high * (1 + 1e-12)))
        rows.append(consistent(section, peril, "losses within [threshold, PML] (custom: table range)", name,
                               f"[{low:,.0f}, {high:,.0f}]",
                               f"[{hit.min():,.0f}, {hit.max():,.0f}]" if hit.size else "no loss", within))
        expected = expected_hit_share(inputs, lob)
        share = hit.size / values.size
        z = (share - expected) / math.sqrt(expected * (1 - expected) / values.size) if 0 < expected < 1 else None
        if z is None:
            ok = share == expected
            rows.append(consistent(section, peril, "share of events hitting the LoB vs 1 - miss factor", name,
                                   expected, share, ok))
        else:
            rows.append(row(section, peril, "share of events hitting the LoB vs 1 - miss factor", name, expected,
                            share, NOISE if abs(z) <= Z_BOUND else UNEXPLAINED, gap=relative_gap(expected, share),
                            z=z, note=f"{values.size:,} catfile events; the catfile keeps only the events hitting at least one LoB: expected (1 - miss factor) / (1 - product of all the miss factors)"))
    # fitted laws reproduce their scenarios (exact OEP of the fitted law at RP1 and RP2)
    scenarios = pd.read_csv(py_dir / "backtests" / "scenarios.csv", float_precision="round_trip")
    for _, line in scenarios[scenarios["check"].isin(["RP1", "RP2"])].iterrows():
        lob = inputs.lobs.get(line["lob"])
        law = lob.severity_law.value if lob is not None else "?"
        gap = relative_gap(line["target_loss"], line["exact_loss"])
        ok = abs(gap) < 1e-6
        status = CONSISTENT if ok else (DECISION if law == "Pareto Right Truncated" else UNEXPLAINED)
        rows.append(row(section, peril, "fitted law reproduces its scenario (exact OEP)",
                        f"{line['lob']} {line['check']} (RP {line['return_period']:g})", float(line["target_loss"]),
                        float(line["exact_loss"]), status, gap=gap,
                        note="Pareto Right Truncated has one free parameter: it cannot match both scenarios "
                             "(warning CAL-SCENARIO-GAP; law to be removed)" if status == DECISION else ""))
    # simulated correlations against the inputs
    correlations = pd.read_csv(py_dir / "backtests" / "correlations.csv", float_precision="round_trip")
    n = events
    for _, line in correlations.iterrows():
        rho, sim = float(line["input"]), float(line["simulated"])
        if abs(rho) >= 1:
            rows.append(consistent(section, peril, "simulated correlation vs input",
                                   f"{line['lob_1']} / {line['lob_2']}", rho, sim, abs(sim - rho) < 1e-9))
            continue
        z = (math.atanh(sim) - math.atanh(rho)) * math.sqrt(n - 3)
        rows.append(row(section, peril, "simulated correlation vs input", f"{line['lob_1']} / {line['lob_2']}",
                        rho, sim, NOISE if abs(z) <= Z_BOUND else UNEXPLAINED, gap=sim - rho, z=z,
                        note="normal-scale correlation of the simulated events (Fisher z)"))
    # aep_oep_catfile.csv recomputed from the catfile at RP 200
    curves = pd.read_csv(py_dir / "backtests" / "aep_oep_catfile.csv", float_precision="round_trip")
    figures = catfile_figures(frame, columns, CATFILE_YEARS)
    for column in ["Total_Loss", *columns]:
        for curve, index in (("AEP", 1), ("OEP", 2)):
            published = curves[(curves["curve"] == curve) & (curves["RP"] == KEY_RP)][column]
            if published.empty:
                continue
            gap = relative_gap(figures[column][index], float(published.iloc[0]))
            rows.append(row(section, peril, "aep_oep_catfile.csv vs Python catfile", f"{column} {curve} 200",
                            figures[column][index], float(published.iloc[0]),
                            CONSISTENT if abs(gap) < 1e-9 else UNEXPLAINED, gap=gap))
    # result_report.xlsx executive summary = stec.csv (millions)
    report = openpyxl.load_workbook(py_dir / "result_report.xlsx", read_only=True, data_only=True)["Report"]
    labels = {line[1]: line[5] for line in report.iter_rows(min_row=1, max_row=20, values_only=True)
              if line and len(line) > 5 and isinstance(line[1], str)}
    total = figures["Total_Loss"]
    for label, value in ((f"FY{params.target_year} STEC", total[3]), (f"FY{params.target_year} 200y AEP", total[1]),
                         (f"FY{params.target_year} 200y OEP", total[2]),
                         (f"FY{params.target_year} mean annual loss", total[0])):
        published = labels.get(label)
        ok = published is not None and abs(float(published) * 1e6 - value) <= 1e-9 * max(abs(value), 1)
        rows.append(consistent(section, peril, "result_report.xlsx (millions) vs Python catfile", label, value,
                               None if published is None else float(published) * 1e6, ok))
    return rows


def coherence_r(peril, inputs, r_frame, columns):
    section = "6. Coherence R"
    rows = []
    for name, lob in inputs.lobs.items():
        if name not in r_frame.columns:
            continue
        values = r_frame[name].to_numpy(float)
        hit = values[values > 0]
        if lob.scenario is not None:
            low, high = lob.scenario.threshold, lob.scenario.pml
        else:
            low, high = float(np.min(lob.custom_losses[lob.custom_losses > 0])), float(np.max(lob.custom_losses))
        within = bool(hit.size == 0 or (hit.min() >= low * (1 - 1e-12) and hit.max() <= high * (1 + 1e-12)))
        rows.append(consistent(section, peril, "losses within [threshold, PML] (custom: table range)", name,
                               f"[{low:,.0f}, {high:,.0f}]",
                               f"[{hit.min():,.0f}, {hit.max():,.0f}]" if hit.size else "no loss", within))
        expected = expected_hit_share(inputs, lob)
        share = hit.size / values.size
        if 0 < expected < 1:
            z = (share - expected) / math.sqrt(expected * (1 - expected) / values.size)
            rows.append(row(section, peril, "share of events hitting the LoB vs 1 - miss factor", name, expected,
                            share, NOISE if abs(z) <= Z_BOUND else UNEXPLAINED, gap=relative_gap(expected, share),
                            z=z, note=f"{values.size:,} catfile events; the catfile keeps only the events hitting at least one LoB: expected (1 - miss factor) / (1 - product of all the miss factors)"))
    return rows


FULL_YEARS = e2e.FULL_YEARS
CATFILE_YEARS = e2e.CATFILE_YEARS


def compare_peril(source_dir, folder, peril_row, run_values, work):
    peril = folder
    slug = folder.replace("/", "_").replace(" ", "_")
    print(f"\n=== {peril}")
    legacy_dir = write_r_inputs(source_dir / folder, peril_row, run_values, work / "r" / "inputs" / slug)
    ok_r, seconds_r, r_out = run_r(legacy_dir, work / "r")
    print(f"  R run: {'OK' if ok_r else 'FAILED'} in {seconds_r:.0f} s")
    exit_code, seconds_py, py_inputs, py_output = run_python(source_dir, folder, peril_row, run_values,
                                                             work / "python")
    print(f"  Python run: exit code {exit_code} in {seconds_py:.0f} s")
    timing = {"R seconds": seconds_r, "Python seconds": seconds_py}
    rows = [row("0. Runs", peril, "run", "Python exit code", 0, exit_code,
                IDENTICAL if exit_code == 0 else UNEXPLAINED, note=f"{seconds_py:.0f} s")]
    if exit_code != 0:
        rows.append(row("0. Runs", peril, "run", "R run", "completed", "completed" if ok_r else "failed",
                        IDENTICAL if ok_r else UNEXPLAINED, note=f"{seconds_r:.0f} s (log: r/run.log)"))
        return rows, [], timing
    py_dir = py_output / folder
    inputs, _ = load_peril(py_inputs / folder, py_inputs)
    n_custom = sum(lob.custom_losses is not None for lob in inputs.lobs.values())
    mixed = 0 < n_custom < len(inputs.lobs)
    if ok_r:
        rows.append(row("0. Runs", peril, "run", "R run", "completed", "completed", IDENTICAL,
                        note=f"{seconds_r:.0f} s (log: r/run.log)"))
    else:
        rows.append(row("0. Runs", peril, "run", "R run", "completed", "failed", R_DEFECT if mixed else UNEXPLAINED,
                        note=(f"BUG-006: the peril mixes {len(inputs.lobs) - n_custom} scenario LoBs and {n_custom} "
                              "custom LoBs; R's custom loop runs over all the LoBs and reads lob_names_custom beyond "
                              "its end ('undefined columns selected' in 2-fit_custom.R). R gives no output: only the "
                              "Python coherence checks are made. " if mixed else "")
                        + f"{seconds_r:.0f} s (log: r/run.log)"))
    py_catfiles = [p for p in (py_dir / "catfile").glob("*.csv") if "fullsize" not in p.name]
    py_frame, columns = e2e.read_catfile(py_catfiles[0])
    summary = pd.read_excel(py_output / "summary.xlsx", sheet_name="Perils").set_index("peril").loc[peril]
    if not ok_r:
        lob_names = [c for c in columns if c != "Total_Loss"]
        if "Total_Loss" not in py_frame.columns:
            py_frame["Total_Loss"] = py_frame[lob_names].sum(axis=1)
        rows += coherence_python(peril, inputs, py_inputs, folder, py_dir, py_output, py_frame, lob_names, summary)
        return rows, [], timing
    rows += compare_inputs(peril, legacy_dir, py_inputs, folder, r_out)

    r_catfiles = list((r_out / "3.Reporting" / "Remetrica").glob("*.csv"))
    r_frame, columns = e2e.read_catfile(r_catfiles[0])
    lob_names = [c for c in columns if c != "Total_Loss"]
    rows += adopt(e2e.compare_frequency(peril, peril, r_out, py_dir), "2. Calibration")
    rows += adopt(e2e.compare_severities(peril, peril, r_out, py_dir, lob_names), "2. Calibration")
    rows += compare_fitting_errors(peril, r_out, py_dir)
    rows += adopt(e2e.compare_catfile_format(peril, peril, r_catfiles[0], py_catfiles[0], r_frame, py_frame,
                                             int(py_frame["EventID"].iloc[0])), "3. Catfile")
    rows = [naming_decision(r) for r in rows]
    for frame in (r_frame, py_frame):
        if "Total_Loss" not in frame.columns:
            frame["Total_Loss"] = frame[lob_names].sum(axis=1)
    rows += adopt(e2e.compare_catfile_statistics(peril, peril, r_frame, py_frame, lob_names), "3. Catfile")
    rows += adopt(e2e.compare_scenarios(peril, peril, r_out / "3.Reporting", py_dir), "4. Backtests")
    events = int(summary["simulated events"])
    rows += adopt(e2e.compare_correlations(peril, peril, r_out / "3.Reporting", py_dir, events, events), "4. Backtests")
    rows += compare_full_simulation(peril, r_out, py_dir, FULL_YEARS, inputs)

    raw = r_raw_data(r_out)
    r_fig = catfile_figures(r_frame, lob_names, CATFILE_YEARS)
    py_fig = catfile_figures(py_frame, lob_names, CATFILE_YEARS)
    published_rows, reconciliation = compare_published(peril, raw, r_fig, py_fig, py_dir, summary)
    rows += published_rows
    rows += coherence_python(peril, inputs, py_inputs, folder, py_dir, py_output, py_frame, lob_names, summary)
    rows += coherence_r(peril, inputs, r_frame, lob_names)
    return rows, reconciliation, timing


# ------------------------------------------------------------------------------- report

def gap_explanation(line):
    """One sentence for the Gaps sheet."""
    if line["status"] == NOISE:
        return f"Monte Carlo noise (z = {float(line['z-score']):+.2f}). " + (line["explanation"] or "")
    return line["explanation"] or STATUSES[line["status"]]


def write_report(path, table, reconciliation, meta):
    table = table.copy()
    table["order"] = table["status"].map(SEVERITY_ORDER)
    gaps = table[~table["status"].isin([IDENTICAL, CONSISTENT])].copy()
    gaps["abs z"] = pd.to_numeric(gaps["z-score"], errors="coerce").abs()
    gaps = gaps.sort_values(["order", "abs z"], ascending=[True, False])
    gaps["why"] = gaps.apply(gap_explanation, axis=1)
    by_section = table.groupby(["section", "status"]).size().unstack(fill_value=0)
    by_section = by_section[[s for s in STATUSES if s in by_section.columns]].reset_index()
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        pd.DataFrame(list(meta.items()), columns=["item", "value"]).to_excel(writer, sheet_name="Summary", index=False, startrow=2)
        by_section.to_excel(writer, sheet_name="Summary", index=False, startrow=len(meta) + 5)
        gaps[["peril", "section", "check", "item", "R", "Python", "relative gap", "z-score", "status", "why"]] \
            .to_excel(writer, sheet_name="Gaps", index=False)
        pd.DataFrame(reconciliation).to_excel(writer, sheet_name="STEC reconciliation", index=False)
        table.drop(columns="order").to_excel(writer, sheet_name="Comparisons", index=False)
        pd.DataFrame([{"status": s, "count": int((table["status"] == s).sum()), "meaning": text}
                      for s, text in STATUSES.items()]).to_excel(writer, sheet_name="Status definitions", index=False)
    workbook = openpyxl.load_workbook(path)
    fills = {IDENTICAL: "C6EFCE", TEXT: "DDEBF7", ROUNDED: "DDEBF7", DECISION: "E2EFDA", R_DEFECT: "FCE4D6",
             NOISE: "FFF2CC", CONSISTENT: "C6EFCE", UNEXPLAINED: "FFC7CE"}
    header = openpyxl.styles.PatternFill("solid", fgColor="2F3E6B")
    for sheet in workbook.worksheets:
        header_rows = [3, len(meta) + 6] if sheet.title == "Summary" else [1]
        for r in header_rows:
            for cell in sheet[r]:
                if cell.value is not None:
                    cell.font = openpyxl.styles.Font(bold=True, color="FFFFFF")
                    cell.fill = header
        for column in range(1, sheet.max_column + 1):
            sheet.column_dimensions[openpyxl.utils.get_column_letter(column)].width = 20
        names = [c.value for c in sheet[1]]
        if "status" in names:
            index = names.index("status") + 1
            for r in range(2, sheet.max_row + 1):
                cell = sheet.cell(r, index)
                if cell.value in fills:
                    cell.fill = openpyxl.styles.PatternFill("solid", fgColor=fills[cell.value])
        if sheet.title != "Summary":
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
    summary = workbook["Summary"]
    summary["A1"] = "Sample folder: R tool vs Python tool, coherence checks and STEC reconciliation"
    summary["A1"].font = openpyxl.styles.Font(bold=True, size=14, color="2F3E6B")
    summary.column_dimensions["B"].width = 110
    for name, column, width in (("Gaps", "J", 90), ("Gaps", "D", 45), ("Comparisons", "J", 80),
                                ("Comparisons", "D", 45), ("Status definitions", "C", 100)):
        workbook[name].column_dimensions[column].width = width
    workbook.save(path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="sample input folder (Python format)")
    parser.add_argument("--peril", action="append", default=[], help="peril folder, e.g. 'AXA France/Marine'")
    parser.add_argument("--all", action="store_true", help="every peril of parameters.xlsx")
    args = parser.parse_args(argv)
    source = args.folder.resolve()
    run_values, peril_rows = read_parameters_workbook(source / PARAMETERS_FILE)
    rows_by_folder = {r[FOLDER_KEY]: r for _, r in peril_rows}
    folders = list(rows_by_folder) if args.all else args.peril
    unknown = [f for f in folders if f not in rows_by_folder]
    if not folders or unknown:
        parser.error(f"unknown or no peril folder: {unknown or 'give --peril or --all'}")
    started = datetime.now()
    work_root = OUTPUT_ROOT / f"{started:%Y%m%d_%H%M%S}"
    work_root.mkdir(parents=True)          # new folder: nothing is ever overwritten or deleted
    rows, reconciliation, timings = [], [], {}
    for folder in folders:
        work = work_root / folder.replace("/", "_").replace(" ", "_")
        work.mkdir()
        peril_rows_, peril_reconciliation, timing = compare_peril(source, folder, rows_by_folder[folder],
                                                                  run_values, work)
        rows += peril_rows_
        reconciliation += peril_reconciliation
        timings[folder] = timing
    table = pd.DataFrame(rows)
    counts = Counter(table["status"])
    z = pd.to_numeric(table["z-score"], errors="coerce")
    meta = {
        "Date": f"{started:%Y-%m-%d %H:%M}",
        "Input folder": source.name,
        "Perils": ", ".join(folders),
        "Settings": f"{int(run_values['simulated_years']):,} simulated years, {int(run_values['catfile_years']):,} "
                    "catfile years, no AoC / YoY",
        "Run times": "; ".join(f"{f}: R {t['R seconds']:.0f} s, Python {t['Python seconds']:.0f} s"
                               for f, t in timings.items()),
        "Comparisons": f"{len(table):,}",
        "Result": ", ".join(f"{s} {counts[s]}" for s in STATUSES if counts.get(s)),
        "Largest |z|": f"{z.abs().max():.2f}" if z.notna().any() else "-",
        "Method": "see the docstring of validation/parity/compare_sample_with_r.py",
    }
    path = work_root / "sample_parity.xlsx"
    write_report(path, table, reconciliation, meta)
    print("\nStatus counts:")
    for status in STATUSES:
        if counts.get(status):
            print(f"  {status:<36} {counts[status]:>6,}")
    print(f"Largest |z|: {meta['Largest |z|']}")
    print(f"Report: {path}")
    return 1 if counts.get(UNEXPLAINED) else 0


if __name__ == "__main__":
    sys.exit(main())
