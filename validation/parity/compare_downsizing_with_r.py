"""Exact comparison of the R and Python downsizing, catfile and STEC, with an Excel report.

The downsizing is deterministic: given the same full-size simulation, R and Python must
give the same catfile. Python is applied to the full-size catfiles written by the R
reference runs (validation/parity/run_r_reference.py, kept outside the repository) and compared with
what R wrote from the same simulation:

  * ReMetrica catfile: kept years, event IDs, losses, and the file text itself (header,
    quotes, number format), character for character;
  * "Catfile downsizing step - AEP check": total AEP before / after downsizing at R's
    return periods, mean and standard deviation (R writes millions, 15 digits);
  * STEC, AEP and OEP of the catfile (R create_STEC_AEP_OEP_per_lob, frozen in hexadecimal
    by validation/parity/dump_r_downsizing.R in tests/data/r_reference/<case>/<peril>/);
  * the synthetic R case of tests/data/r_reference/downsizing (20,000 years, 2,000 catfile
    years: there the R STEC uses its hard-coded 50,000 years, BUG-009, and Python is
    compared with that convention emulated).

R's full-size catfile holds the losses rounded to 15 significant digits by data.table's
fwrite, while R downsized its losses in memory and wrote the ReMetrica catfile with
write.csv: the two roundings of the same value can differ by one unit in the 15th
digit. Python, which only sees the fwrite text, can therefore reproduce the R losses of
the 8 runs within those two roundings only (relative gap below 2e-14); the exact,
bit-for-bit proof is the synthetic case, whose simulation is frozen in hexadecimal.

Status: "Identical" (bit for bit, or same text), "Equal within R's 15-digit rounding"
(relative gap below 2e-14, explained above) or UNEXPLAINED; the tool exits with code 1 if
any comparison is UNEXPLAINED.

Usage:
    python3 validation/parity/compare_downsizing_with_r.py [--output <folder>]
"""

import argparse
import csv
import os
import platform
import sys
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
from multiline.downsizing.backtest import (CATFILE_RETURN_PERIODS, catfile_curves, downsizing_backtest,  # noqa: E402
                                           stec)
from multiline.downsizing.catfile import Catfile, build_catfile  # noqa: E402
from multiline.reporting.tables import r_number, write_remetrica_catfile  # noqa: E402
from multiline.simulation.losses import SimulationResult, TOTAL  # noqa: E402

R_OUTPUT_ROOT = paths.OUTPUT_ROOT / "r_reference" / "calibration"
REFERENCE_DIR = paths.REFERENCE_DIR
DEFAULT_OUTPUT = paths.OUTPUT_ROOT / "parity"
SIMULATED_YEARS = 1_000_000      # simulation_size of the R test runs (tests/data/generate_test_inputs.py)
CATFILE_YEARS = 50_000           # simulation_catfile of the R test runs
ROUNDED = "Equal within R's 15-digit rounding"
ROUNDING_TOLERANCE = 2e-14       # two independent roundings to 15 significant digits (5e-15 each), with margin
CATEGORIES = {
    "Identical": "Python value equal to the R value bit for bit (R value frozen in hexadecimal, or text equal "
                 "character for character).",
    ROUNDED: "Relative gap below 2e-14: R's full-size catfile (fwrite) and R's own outputs (write.csv) round "
             "the same in-memory value to 15 significant digits separately; Python only sees the fwrite text.",
    "UNEXPLAINED": "Difference with R: a defect to investigate.",
}


def hexa(text):
    return float.fromhex(text)


def read_full_size(path):
    """SimulationResult from an R full-size catfile (Year, EventID, LoBs..., Total_Loss)."""
    frame = pd.read_csv(path)
    lobs = [name for name in frame.columns if name not in ("Year", "EventID", "Total_Loss")]
    return SimulationResult(lobs, SIMULATED_YEARS, frame["Year"].to_numpy(np.int64), frame[lobs].to_numpy(float),
                            np.eye(len(lobs)), "R", 0.0)


def read_r_catfile(path):
    frame = pd.read_csv(path)
    return frame, [name for name in frame.columns if name not in ("Model_ID", "Year", "EventID")]


def row(case, peril, check, item, r_value, python_value, status, note=""):
    return {"case": case, "peril": peril, "check": check, "item": item, "R": r_value, "Python": python_value,
            "status": status, "note": note}


def exact_status(r_value, python_value):
    return "Identical" if r_value == python_value else "UNEXPLAINED"


def relative_gap(r_values, python_values):
    r_values, python_values = np.asarray(r_values, dtype=float), np.asarray(python_values, dtype=float)
    scale = np.where(np.abs(r_values) > 0, np.abs(r_values), 1.0)
    return float(np.max(np.abs(python_values - r_values) / scale)) if r_values.size else 0.0


def rounded_status(r_values, python_values):
    gap = relative_gap(r_values, python_values)
    if gap == 0:
        return "Identical", gap
    return (ROUNDED if gap < ROUNDING_TOLERANCE else "UNEXPLAINED"), gap


def compare_run(case, peril, folder, work):
    rows = []
    reporting = folder / "Central" / "Outputs" / "3.Reporting"
    r_path = next((reporting / "Remetrica").glob("*.csv"))
    r_frame, r_lobs = read_r_catfile(r_path)
    result = read_full_size(next(reporting.glob("*_fullsize_catfile.csv")))
    first_id = int(r_frame["EventID"].iloc[0])
    catfile = build_catfile(result, CATFILE_YEARS, first_id, first_id + 10 ** 9, r_lobs)

    rows.append(row(case, peril, "catfile", "events", len(r_frame), catfile.events,
                    exact_status(len(r_frame), catfile.events)))
    same_shape = len(r_frame) == catfile.events
    for column, values in (("Year", catfile.event_years), ("EventID", catfile.event_ids)):
        equal = same_shape and np.array_equal(r_frame[column].to_numpy(np.int64), values)
        rows.append(row(case, peril, "catfile", f"{column} of every event", "", "", exact_status(equal, True)))
    for position, lob in enumerate(r_lobs):
        if same_shape:
            status, gap = rounded_status(r_frame[lob].to_numpy(float), catfile.losses[:, position])
        else:
            status, gap = "UNEXPLAINED", np.nan
        rows.append(row(case, peril, "catfile", f"{lob} losses of every event", "", "", status,
                        f"largest relative gap {gap:.1e}"))

    # file format: Python writes R's own values exactly as R wrote them
    r_text = r_path.read_text(encoding="utf-8").splitlines()
    r_catfile = Catfile(r_lobs, CATFILE_YEARS, catfile.kept_years, r_frame["Year"].to_numpy(np.int64),
                        r_frame["EventID"].to_numpy(np.int64), r_frame[r_lobs].to_numpy(float))
    python_path = write_remetrica_catfile(work / f"{case}_{peril}_{r_path.name}", r_catfile)
    python_text = python_path.read_text(encoding="utf-8").splitlines()
    python_path.unlink()
    rows.append(row(case, peril, "catfile format", "header line", r_text[0], python_text[0],
                    exact_status(r_text[0], python_text[0])))
    rows.append(row(case, peril, "catfile format", f"text of the {len(r_text) - 1:,} event lines (quoted model ID, "
                    "integers, losses with 15 digits in R's notation)", "", "",
                    exact_status(r_text[1:], python_text[1:])))

    # R "Catfile downsizing step - AEP check" (millions, written by write.csv with 15 digits)
    check = pd.read_csv(next(reporting.glob("*Catfile downsizing step - AEP check.csv")), dtype=str)
    python_rows = {(r.statistic): r for r in downsizing_backtest(result, catfile)
                   if r.column == TOTAL and r.curve == "AEP"}
    for _, line in check.iterrows():
        statistic = {"PP_mean": "mean", "PP_sd": "standard deviation"}.get(line["RP"], f"RP {line['RP']}")
        values = python_rows[statistic]
        for label, r_text, python_value in (("full size", line.iloc[1], values.full_size),
                                            ("catfile", line.iloc[2], values.catfile)):
            python_text = r_number(python_value / 1e6)
            status = "Identical" if python_text == r_text else rounded_status([float(r_text)], [python_value / 1e6])[0]
            rows.append(row(case, peril, "downsizing AEP check", f"total AEP {statistic}, {label} (millions)",
                            r_text, python_text, status))

    # STEC and curves of R's catfile (R values frozen in hexadecimal by validation/parity/dump_r_downsizing.R)
    reference = REFERENCE_DIR / case / peril
    rows += compare_stec(case, peril, r_catfile, reference / "stec.csv")
    python_curves = catfile_curves(r_catfile)
    with open(reference / "catfile_aep_oep.csv", newline="") as handle:
        reader = csv.reader(handle)
        header = next(reader)
        r_curves = {int(line[0]): [hexa(value) for value in line[1:]] for line in reader}
    for position, name in enumerate(header[1:]):
        curve, column = name.split("_", 1)
        column_index = r_catfile.curve_names.index(TOTAL if column == "Total" else column)
        python_values = python_curves[curve][:, column_index]
        r_values = np.array([r_curves[rp][position] for rp in CATFILE_RETURN_PERIODS])
        identical = np.array_equal(python_values, r_values)
        rows.append(row(case, peril, "catfile AEP / OEP", f"{curve} {column}, {len(r_values)} return periods",
                        "", "", exact_status(identical, True)))
    return rows


def compare_stec(case, peril, catfile, path):
    rows = []
    python = stec(catfile)
    with open(path, newline="") as handle:
        for line in list(csv.reader(handle))[1:]:
            statistic, column, value = line
            values = python[TOTAL if column == "Total" else column]
            python_value = {"Mean": values[0], "AEP 200": values[1], "STEC": values[2]}[statistic]
            rows.append(row(case, peril, "STEC", f"{statistic} {column}", hexa(value), python_value,
                            exact_status(hexa(value), python_value)))
    return rows


def compare_synthetic():
    """tests/data/r_reference/downsizing: catfile, downsizing check and STEC (R's 50,000 years emulated)."""
    folder = REFERENCE_DIR / "downsizing"
    case, peril = "synthetic", "Hull / Cargo / Liability"
    with open(folder / "simulation.csv", newline="") as handle:
        lines = list(csv.reader(handle))
    lobs = lines[0][2:]
    years = np.array([int(line[0]) for line in lines[1:]], dtype=np.int64)
    losses = np.array([[hexa(value) for value in line[2:]] for line in lines[1:]])
    result = SimulationResult(lobs, 20_000, years, losses, np.eye(len(lobs)), "R", 0.0)
    catfile = build_catfile(result, 2_000, 1_001, 10 ** 9)
    with open(folder / "r_catfile.csv", newline="") as handle:
        r_lines = list(csv.reader(handle))[1:]
    rows = [row(case, peril, "catfile", "events", len(r_lines), catfile.events,
                exact_status(len(r_lines), catfile.events))]
    equal = len(r_lines) == catfile.events and all(
        int(line[1]) == year and int(line[2]) == event_id and [hexa(v) for v in line[3:]] == list(loss)
        for line, year, event_id, loss in zip(r_lines, catfile.event_years, catfile.event_ids, catfile.losses))
    rows.append(row(case, peril, "catfile", "Year, EventID and losses of every event", "", "",
                    exact_status(equal, True)))
    python_rows = {r.statistic: r for r in downsizing_backtest(result, catfile)
                   if r.column == TOTAL and r.curve == "AEP"}
    with open(folder / "r_downsizing_check.csv", newline="") as handle:
        for line in list(csv.reader(handle))[1:]:
            statistic = {"PP_mean": "mean", "PP_sd": "standard deviation"}.get(line[0], f"RP {line[0]}")
            values = python_rows[statistic]
            for label, r_value, python_value in (("full size", hexa(line[1]), values.full_size / 1e6),
                                                 ("catfile", hexa(line[2]), values.catfile / 1e6)):
                rows.append(row(case, peril, "downsizing AEP check", f"total AEP {statistic}, {label} (millions)",
                                r_value, python_value, exact_status(r_value, python_value)))
    emulated = Catfile(catfile.lob_names, 50_000, catfile.kept_years, catfile.event_years, catfile.event_ids,
                       catfile.losses)
    for line in compare_stec(case, peril, emulated, folder / "r_stec_50000.csv"):
        line["note"] = "R's hard-coded 50,000 years emulated (BUG-009)"
        rows.append(line)
    return rows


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
    fills = {"Identical": "C6EFCE", ROUNDED: "DDEBF7", "UNEXPLAINED": "FFC7CE"}
    for sheet in workbook.worksheets:
        for header_row in {"Summary": [3, len(meta) + 6]}.get(sheet.title, [1]):
            for cell in sheet[header_row]:
                if cell.value is not None:
                    cell.font = Font(bold=True, color="FFFFFF")
                    cell.fill = header_fill
        for column in range(1, sheet.max_column + 1):
            sheet.column_dimensions[get_column_letter(column)].width = 24
        if sheet.title in ("Comparisons", "Status definitions"):
            status_column = [cell.value for cell in sheet[1]].index("status") + 1
            for line in range(2, sheet.max_row + 1):
                cell = sheet.cell(line, status_column)
                if cell.value in fills:
                    cell.fill = PatternFill("solid", fgColor=fills[cell.value])
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
    workbook["Summary"]["A1"] = "Downsizing, catfile and STEC: R tool vs Python migration (exact comparison)"
    workbook["Summary"]["A1"].font = Font(bold=True, size=14, color="00008F")
    workbook["Summary"].column_dimensions["B"].width = 110
    for line in workbook["Summary"].iter_rows(min_row=4, max_row=len(meta) + 3):
        line[1].alignment = Alignment(wrap_text=True, vertical="top")
    workbook["Comparisons"].column_dimensions["D"].width = 45
    workbook["Status definitions"].column_dimensions["C"].width = 110
    workbook.save(path)


def run_comparison(output=DEFAULT_OUTPUT):
    """Run the comparison. Returns (Excel path, {status: count})."""
    started = datetime.now()
    work = Path(output) / f"downsizing_{started:%Y%m%d_%H%M%S}"
    work.mkdir(parents=True, exist_ok=True)
    rows = []
    # the R runs whose STEC and catfile curves were frozen by validation/parity/dump_r_downsizing.R (the test cases);
    # other R runs (e.g. the real example) are compared end to end by compare_end_to_end_with_r.py
    runs = sorted(path for path in R_OUTPUT_ROOT.glob("*/outputs/*/Central/Outputs/3.Reporting/Remetrica")
                  if (REFERENCE_DIR / path.parents[5].name / path.parents[3].name / "stec.csv").is_file())
    if not runs:
        raise SystemExit(f"No R reference run found in {R_OUTPUT_ROOT}: run validation/parity/run_r_reference.py first")
    for remetrica in runs:
        peril_dir = remetrica.parents[3]
        case, peril = peril_dir.parents[1].name, peril_dir.name
        print(f"- {case}/{peril}")
        rows += compare_run(case, peril, peril_dir, work)
    print("- synthetic R case (tests/data/r_reference/downsizing)")
    rows += compare_synthetic()
    table = pd.DataFrame(rows)
    counts = Counter(table["status"])
    meta = {
        "Date": f"{started:%Y-%m-%d %H:%M}",
        "Python tool": f"multiline {__version__} (multiline.downsizing, multiline.reporting.tables)",
        "R tool": "3-random_loss_generator.R (downsizing, write.csv of the ReMetrica catfile) and "
                  "create_STEC_AEP_OEP_per_lob (3-random_loss_generatorfunctions.R), unchanged",
        "R data": f"full-size and ReMetrica catfiles of the {len(runs)} perils of the R reference runs "
                  f"({os.path.relpath(R_OUTPUT_ROOT, REPO_DIR)}); STEC and catfile curves frozen by validation/parity/dump_r_downsizing.R; synthetic "
                  "R case tests/data/r_reference/downsizing",
        "Python version": f"{platform.python_version()}, numpy {np.__version__}",
        "Method": "Python downsizes R's own full-size simulation (8 runs, read from R's fwrite text) and R's "
                  "synthetic simulation (frozen in hexadecimal): kept years, event IDs, losses, downsizing check. "
                  "STEC, AEP and OEP are computed by Python on R's own catfile and compared bit for bit; the catfile "
                  "text is rewritten by Python from R's values and compared character for character. Losses of the "
                  "8 runs: equal within R's two 15-digit roundings (relative gap below 2e-14), see Status "
                  "definitions.",
        "Comparisons": f"{len(table):,}",
        "Result": f"UNEXPLAINED {counts.get('UNEXPLAINED', 0)}",
        "Regenerate": "python3 validation/parity/compare_downsizing_with_r.py",
    }
    path = work / "downsizing_r_vs_python.xlsx"
    write_excel(path, table, meta)
    print("\nStatus counts:")
    for name in CATEGORIES:
        if counts.get(name):
            print(f"  {name:<36} {counts[name]:>6,}")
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
