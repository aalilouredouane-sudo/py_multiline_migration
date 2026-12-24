"""Large statistical comparison of the R and Python simulations, with an Excel report.

The R simulation (multiline_losses of 3-random_loss_generatorfunctions.R, run unchanged
by validation/parity/r_eval_simulation.R) and the Python simulation (multiline.simulation) are run on
a grid of perils: 5 frequencies (Poisson and Negative Binomial, 0.05 to 3 events a year)
x 4 sets of LoBs (one LoB; three laws with miss factors; five LoBs with the Pareto RT and
a custom table; LoBs correlated at 1 and negatively), 1,000,000 years each.

R and Python cannot draw the same random numbers: every comparison is a statistical
test, with the exact model as arbiter where it is known:

  * AEP / OEP of the total and of each LoB at 9 return periods: numbers of R years and
    of Python years reaching the Python loss (two-sample z-score, pooled proportion);
  * OEP of each LoB: number of R years and of Python years reaching the exact OEP loss of
    the calibrated law, against the exact probability of reaching it (z-score of each
    simulation against the exact model; at the PML the probability includes the losses
    capped at the PML, so it can exceed 1 / RP);
  * mean annual loss of the total and of each LoB (two-sample z-score);
  * mean number of events per year (z-score against the frequency);
  * simulated correlation of the normal variates (z-score against the input).

A comparison is "Consistent" when every z-score is within +/-4.5 (a correct simulation
exceeds it with a probability below 1e-5): any other result is UNEXPLAINED and the tool
exits with code 1.

Usage:
    python3 validation/parity/compare_simulation_with_r.py [--r-functions <folder>] [--output <folder>]
                                               [--years N]
Requires R (Rscript) with the packages data.table and dplyr.
"""

import argparse
import math
import os
import platform
import subprocess
import sys
import tempfile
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
from multiline.common.issues import IssueLog  # noqa: E402
from multiline.inputs.reading import load_peril  # noqa: E402
from multiline.severity.fitting import calibrate_peril  # noqa: E402
from multiline.severity.laws import Custom, GeneralizedPareto, Lognormal, ParetoRightTruncated, Weibull  # noqa: E402
from multiline.severity.oep import oep_loss, oep_return_period  # noqa: E402
from multiline.simulation.losses import r_quantile_type4, simulate_peril  # noqa: E402
from tests.builders import write_peril  # noqa: E402

DEFAULT_R_FUNCTIONS = paths.R_FUNCTIONS_DIR
DEFAULT_OUTPUT = paths.OUTPUT_ROOT / "parity"
YEARS = 1_000_000
RETURN_PERIODS = [5, 10, 20, 50, 100, 200, 250, 500, 1000]
Z_BOUND = 4.5

FREQUENCIES = {
    "Poisson 0.05": (0.05, 0.05),
    "Poisson 0.5": (0.5, 0.5),
    "Poisson 3": (3.0, 3.0),
    "NegBin 0.08/0.12": (0.08, 0.12),
    "NegBin 1/4": (1.0, 4.0),
}


def lob(law, threshold, loss1, loss2, pml, mf):
    return {"law": law, "threshold": threshold, "rp1": 100, "loss1": loss1, "rp2": 500, "loss2": loss2,
            "pml": pml, "mf": mf}


def correlation(names, rho, pairs=None):
    pairs = pairs or {}
    return {a: {b: 1.0 if a == b else pairs.get((a, b), pairs.get((b, a), rho)) for b in names} for a in names}


HULL = lob("Lognormale", 1e6, 5e6, 2e7, 1e8, 0.0)
PROPERTY = lob("Weibull", 1e6, 4e6, 1.5e7, 6e7, 0.3)
LIABILITY = lob("Generalized Pareto", 5e5, 3e6, 1.2e7, 2e7, 0.6)
WORKERS = lob("Pareto Right Truncated", 2e5, 1e6, 4e6, 3e7, 0.2)
CARGO = {"losses": np.linspace(2e5, 5e7, 11), "mf": 0.1}
LOB_SETS = {
    "one LoB": ({"Hull": HULL}, {}, correlation(["Hull"], 0.0)),
    "three laws": ({"Hull": HULL, "Property": PROPERTY, "Liability": LIABILITY}, {},
                   correlation(["Hull", "Liability", "Property"], 0.5)),
    "five LoBs": ({"Hull": HULL, "Property": PROPERTY, "Liability": LIABILITY, "Workers": WORKERS}, {"Cargo": CARGO},
                  correlation(["Cargo", "Hull", "Liability", "Property", "Workers"], 0.75)),
    "at 1 and negative": ({"Hull": HULL, "Property": PROPERTY, "Liability": LIABILITY,
                           "Motor": lob("Lognormale", 1e6, 3e6, 1e7, 5e7, 0.5)}, {},
                          correlation(["Hull", "Liability", "Motor", "Property"], 0.0,
                                      {("Hull", "Property"): 1.0, ("Hull", "Liability"): -0.3,
                                       ("Property", "Liability"): -0.3})),
}

CATEGORIES = {
    "Consistent": "every z-score within +/-4.5: R and Python simulate the same model (and, where the exact "
                  "value is known, both agree with it)",
    "Both zero": "R and Python both give a loss of 0 at this return period (fewer years with an event than "
                 "1 / RP): nothing to compare",
    "UNEXPLAINED": "a z-score beyond +/-4.5: to investigate",
}


def hexa(value):
    return float(value).hex()


def build_cases(folder):
    cases = {}
    for frequency_name, (mean, variance) in FREQUENCIES.items():
        for set_name, (lobs, custom, matrix) in LOB_SETS.items():
            name = f"{frequency_name}, {set_name}"
            peril_dir = write_peril(folder / f"case_{len(cases):02d}", lobs=lobs, custom=custom, correlation=matrix,
                                    parameters={"frequency_mean": mean, "frequency_variance": variance})
            peril = load_peril(peril_dir)
            peril = peril[0] if isinstance(peril, tuple) else peril
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                calibration = calibrate_peril(peril, IssueLog())
            if not calibration.complete:
                raise RuntimeError(f"{name}: calibration failed")
            cases[name] = (peril, calibration)
    return cases


def r_severity(severity):
    """(R class, threshold, p1, p2) of a severity law."""
    if isinstance(severity, Lognormal):
        return "lnorm", severity.threshold, severity.meanlog, severity.sdlog
    if isinstance(severity, Weibull):
        return "Weibull", severity.threshold, severity.shape, severity.scale
    if isinstance(severity, GeneralizedPareto):
        return "GPareto", severity.threshold, severity.xi, severity.sigma
    if isinstance(severity, ParetoRightTruncated):
        return "RTPareto", severity.threshold, severity.alpha, 0.0
    if isinstance(severity, Custom):
        return "Custom", severity.threshold, 0.0, 0.0
    raise TypeError(type(severity))


def write_exchange(work, cases, python):
    rows = {"cases": [], "lobs": [], "custom": [], "correlations": [], "levels": []}
    for name, (peril, calibration) in cases.items():
        frequency = calibration.frequency
        rows["cases"].append({"case": name, "class": "Poisson" if frequency.distribution == "Poisson" else "NegBin",
                              "mean": hexa(frequency.mean),
                              "r": hexa(frequency.r) if frequency.distribution != "Poisson" else "",
                              "p": hexa(frequency.p) if frequency.distribution != "Poisson" else ""})
        for lob_name in peril.lob_names:
            severity = calibration.lobs[lob_name].severity
            r_class, threshold, p1, p2 = r_severity(severity)
            rows["lobs"].append({"case": name, "lob": lob_name, "class": r_class, "threshold": hexa(threshold),
                                 "p1": hexa(p1), "p2": hexa(p2), "pml": hexa(peril.lobs[lob_name].pml),
                                 "miss_factor": hexa(peril.lobs[lob_name].miss_factor)})
            if isinstance(severity, Custom):
                rows["custom"] += [{"case": name, "lob": lob_name, "percentile": hexa(p), "loss": hexa(x)}
                                   for p, x in zip(severity.percentiles, severity.losses)]
            for other in peril.lob_names:
                rows["correlations"].append({"case": name, "lob": lob_name, "other": other,
                                             "value": hexa(peril.correlation.loc[lob_name, other])})
        for (curve, column), levels in python[name]["levels"].items():
            rows["levels"] += [{"case": name, "curve": curve, "column": column, "level": hexa(level)}
                               for level in levels]
    for key, table in rows.items():
        columns = {"custom": ["case", "lob", "percentile", "loss"]}.get(key)
        pd.DataFrame(table, columns=columns).to_csv(work / f"{key}.csv", index=False)


def python_side(cases, years):
    """Python simulation of every case: quantiles, exact OEP losses, levels to count in R."""
    results = {}
    for index, (name, (peril, calibration)) in enumerate(cases.items()):
        started = time.perf_counter()
        result = simulate_peril(peril, calibration, years, seed=index)
        aep, oep = result.annual()
        probabilities = 1 - 1 / np.array(RETURN_PERIODS, dtype=float)
        case = {"result": result, "samples": {"AEP": aep, "OEP": oep}, "quantiles": {}, "exact": {}, "levels": {}}
        for curve, sample in case["samples"].items():
            for column, column_name in enumerate(result.curve_names):
                quantiles = r_quantile_type4(sample[:, column], probabilities)
                case["quantiles"][curve, column_name] = quantiles
                levels = [q for q in quantiles if q > 0]
                if curve == "OEP" and column > 0:
                    lob = calibration.lobs[column_name]
                    exact = oep_loss(lob.frequency, lob.severity, RETURN_PERIODS, peril.lobs[column_name].pml)
                    exact = np.nan_to_num(exact, nan=0.0)   # RP below the smallest feasible one: no loss
                    case["exact"][column_name] = exact
                    levels += [x for x in exact if x > 0]
                case["levels"][curve, column_name] = levels
        results[name] = case
        print(f"  Python: {name}, {result.events:,} events ({time.perf_counter() - started:.1f} s)")
    return results


def z_two_sample(count_r, count_python, years):
    """Equality of the shares of years reaching a level in R and in Python (pooled proportion)."""
    pooled = (count_r + count_python) / (2 * years)
    if pooled in (0.0, 1.0):
        return 0.0
    return (count_r - count_python) / math.sqrt(2 * years * pooled * (1 - pooled))


def z_one_sample(count, years, probability):
    return (count - years * probability) / math.sqrt(years * probability * (1 - probability))


def exact_probability(lob, level):
    """Exact probability that the largest loss of the year reaches the level (the atom at the PML included)."""
    return 1.0 / float(oep_return_period(lob.frequency, lob.severity, level))


def compare(cases, python, work, years):
    hex_value = lambda text: float.fromhex(text)  # noqa: E731
    r_levels = pd.read_csv(work / "r_levels.csv", dtype=str)
    r_levels = {(row.case, row.curve, row.column, hex_value(row.level)): int(float(row.reached))
                for row in r_levels.itertuples()}
    r_quantiles = pd.read_csv(work / "r_quantiles.csv", dtype=str)
    r_quantiles = {(row.case, row.curve, row.column, int(float(row.rp))): hex_value(row.quantile)
                   for row in r_quantiles.itertuples()}
    r_moments = pd.read_csv(work / "r_moments.csv", dtype=str).set_index(["case", "column"])
    r_correlations = pd.read_csv(work / "r_correlations.csv", dtype=str)

    rows = []
    for name, (peril, calibration) in cases.items():
        case = python[name]
        result = case["result"]
        for curve in ("AEP", "OEP"):
            sample = case["samples"][curve]
            for column, column_name in enumerate(result.curve_names):
                for index, rp in enumerate(RETURN_PERIODS):
                    python_loss = case["quantiles"][curve, column_name][index]
                    r_loss = r_quantiles[name, curve, column_name, rp]
                    row = {"case": name, "curve": curve, "column": column_name, "return period": rp,
                           "R loss": r_loss, "Python loss": python_loss, "exact loss": None,
                           "z R vs Python": None, "z R vs exact": None, "z Python vs exact": None}
                    if python_loss > 0:
                        row["z R vs Python"] = z_two_sample(r_levels[name, curve, column_name, python_loss],
                                                            int(np.count_nonzero(sample[:, column] >= python_loss)),
                                                            years)
                    if curve == "OEP" and column > 0:
                        exact = float(case["exact"][column_name][index])
                        row["exact loss"] = exact
                    if curve == "OEP" and column > 0 and row["exact loss"] > 0:
                        p = exact_probability(calibration.lobs[column_name], exact)
                        row["z R vs exact"] = z_one_sample(r_levels[name, curve, column_name, exact], years, p)
                        row["z Python vs exact"] = z_one_sample(int(np.count_nonzero(sample[:, column] >= exact)),
                                                                years, p)
                    rows.append(row)
        aep = case["samples"]["AEP"]
        for column, column_name in enumerate(result.curve_names):
            moments = r_moments.loc[(name, column_name)]
            r_mean, r_sd = hex_value(moments["mean"]), hex_value(moments["sd"])
            py_mean, py_sd = aep[:, column].mean(), aep[:, column].std(ddof=1)
            rows.append({"case": name, "curve": "mean annual loss", "column": column_name, "return period": None,
                         "R loss": r_mean, "Python loss": py_mean, "exact loss": None,
                         "z R vs Python": (r_mean - py_mean) / math.sqrt((r_sd ** 2 + py_sd ** 2) / years)})
        frequency = calibration.frequency
        counts = np.bincount(result.event_years - 1, minlength=years)
        moments = r_moments.loc[(name, "Total_Loss")]
        standard_error = math.sqrt(frequency.variance / years)
        rows.append({"case": name, "curve": "events per year", "column": "mean", "return period": None,
                     "R loss": hex_value(moments["mean_events"]), "Python loss": counts.mean(),
                     "exact loss": frequency.mean,
                     "z R vs exact": (hex_value(moments["mean_events"]) - frequency.mean) / standard_error,
                     "z Python vs exact": (counts.mean() - frequency.mean) / standard_error})
        simulated = r_correlations[r_correlations["case"] == name]
        events = int(float(r_moments.loc[(name, "Total_Loss"), "events"]))
        names = result.lob_names
        for row in simulated.itertuples():
            if row.lob >= row.other:
                continue
            rho = float(peril.correlation.loc[row.lob, row.other])
            r_value = hex_value(row.value)
            py_value = result.normal_correlation[names.index(row.lob), names.index(row.other)]
            standard_error = max((1 - rho ** 2) / math.sqrt(events), 1e-12)
            rows.append({"case": name, "curve": "correlation of the variates", "column": f"{row.lob} ~ {row.other}",
                         "return period": None, "R loss": r_value, "Python loss": py_value, "exact loss": rho,
                         "z R vs exact": (r_value - rho) / standard_error,
                         "z Python vs exact": (py_value - rho) / max((1 - rho ** 2) / math.sqrt(result.events), 1e-12)})
    table = pd.DataFrame(rows)
    z_columns = ["z R vs Python", "z R vs exact", "z Python vs exact"]
    largest = table[z_columns].abs().max(axis=1)
    table["largest |z|"] = largest
    both_zero = (table["R loss"] == 0) & (table["Python loss"] == 0) & largest.isna()
    table["status"] = np.where(both_zero, "Both zero", np.where(largest.fillna(0) <= Z_BOUND, "Consistent",
                                                                "UNEXPLAINED"))
    return table


def write_excel(path, table, cases, meta):
    counts = Counter(table["status"])
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        summary = pd.DataFrame(list(meta.items()), columns=["item", "value"])
        summary.to_excel(writer, sheet_name="Summary", index=False, startrow=2)
        kinds = table.groupby(["curve", "status"]).size().unstack(fill_value=0).reset_index()
        kinds.to_excel(writer, sheet_name="Summary", index=False, startrow=len(meta) + 5)
        pd.DataFrame([{"status": name, "comparisons": counts.get(name, 0), "explanation": text}
                      for name, text in CATEGORIES.items()]).to_excel(writer, sheet_name="Status definitions",
                                                                      index=False)
        table.to_excel(writer, sheet_name="Comparisons", index=False)
        description = []
        for name, (peril, calibration) in cases.items():
            for lob_name in peril.lob_names:
                lob = peril.lobs[lob_name]
                description.append({"case": name, "frequency": f"{calibration.frequency.distribution} mean "
                                    f"{calibration.frequency.mean:g}, variance {calibration.frequency.variance:g}",
                                    "LoB": lob_name, "law": lob.severity_law.value, "miss factor": lob.miss_factor,
                                    "threshold": lob.threshold, "PML": lob.pml,
                                    "parameters": str(calibration.lobs[lob_name].severity.parameters())})
        pd.DataFrame(description).to_excel(writer, sheet_name="Cases", index=False)
    workbook = load_workbook(path)
    header_fill = PatternFill("solid", fgColor="00008F")
    fills = {"Consistent": "C6EFCE", "Both zero": "DDEBF7", "UNEXPLAINED": "FFC7CE"}
    for sheet in workbook.worksheets:
        header_rows = {"Summary": [3, len(meta) + 6]}.get(sheet.title, [1])
        for header_row in header_rows:
            for cell in sheet[header_row]:
                if cell.value is not None:
                    cell.font = Font(bold=True, color="FFFFFF")
                    cell.fill = header_fill
        for column in range(1, sheet.max_column + 1):
            sheet.column_dimensions[get_column_letter(column)].width = 22
        if sheet.title in ("Comparisons", "Status definitions"):
            status_column = [cell.value for cell in sheet[1]].index("status") + 1
            for row in range(2, sheet.max_row + 1):
                cell = sheet.cell(row, status_column)
                if cell.value in fills:
                    cell.fill = PatternFill("solid", fgColor=fills[cell.value])
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
    workbook["Summary"]["A1"] = "Simulation: R tool vs Python migration (statistical comparison)"
    workbook["Summary"]["A1"].font = Font(bold=True, size=14, color="00008F")
    workbook["Summary"].column_dimensions["B"].width = 110
    for row in workbook["Summary"].iter_rows(min_row=4, max_row=len(meta) + 3):
        row[1].alignment = Alignment(wrap_text=True, vertical="top")
    workbook["Status definitions"].column_dimensions["C"].width = 110
    workbook.save(path)


def run_comparison(r_functions=DEFAULT_R_FUNCTIONS, output=DEFAULT_OUTPUT, years=YEARS):
    """Run the comparison. Returns (Excel path, {status: count})."""
    started = datetime.now()
    work = Path(output) / f"simulation_{started:%Y%m%d_%H%M%S}"
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        cases = build_cases(Path(tmp) / "inputs")
    print(f"{len(cases)} perils x {years:,} years, in R and in Python")
    start = time.perf_counter()
    python = python_side(cases, years)
    python_seconds = time.perf_counter() - start
    write_exchange(work, cases, python)

    print("Running R ...")
    r_version = subprocess.run(["Rscript", "--version"], capture_output=True, text=True)
    r_version = (r_version.stderr or r_version.stdout).strip()
    start = time.perf_counter()
    subprocess.run(["Rscript", str(paths.PARITY_DIR / "r_eval_simulation.R"), str(r_functions), str(work),
                    str(years)], check=True)
    r_seconds = time.perf_counter() - start

    table = compare(cases, python, work, years)
    counts = Counter(table["status"])
    meta = {
        "Date": f"{started:%Y-%m-%d %H:%M}",
        "Python tool": f"multiline {__version__} (multiline.simulation)",
        "R tool": f"{os.path.relpath(Path(r_functions) / '3-random_loss_generatorfunctions.R', REPO_DIR)} (multiline_losses, unchanged)",
        "R version": r_version,
        "Python version": f"{platform.python_version()}, numpy {np.__version__}",
        "Grid": f"{len(FREQUENCIES)} frequencies ({', '.join(FREQUENCIES)}) x {len(LOB_SETS)} sets of LoBs "
                f"({', '.join(LOB_SETS)}); {years:,} simulated years per peril in R and in Python; scenarios "
                "at RP 100 and 500",
        "Comparisons": f"{len(table):,}; R {r_seconds:.0f} s, Python {python_seconds:.0f} s",
        "Method": "R and Python draw different random numbers: each comparison is a z-score. R vs Python: "
                  "numbers of R and Python years reaching the Python loss at the return period (two samples, "
                  "pooled proportion); vs exact: number of years reaching the exact OEP loss of the calibrated "
                  "law against its exact probability (the losses capped at the PML included), or exact "
                  "frequency, input correlation. Bound +/-4.5.",
        "Result": f"UNEXPLAINED {counts.get('UNEXPLAINED', 0)}; largest |z| {table['largest |z|'].max():.2f} "
                  f"over {table['largest |z|'].notna().sum():,} comparisons with a z-score (expected for "
                  f"independent normal z-scores: about {math.sqrt(2 * math.log(table['largest |z|'].notna().sum())):.1f})",
        "Regenerate": "python3 validation/parity/compare_simulation_with_r.py",
    }
    path = work / "simulation_r_vs_python.xlsx"
    write_excel(path, table, cases, meta)
    print("\nStatus counts:")
    for name in CATEGORIES:
        if counts.get(name):
            print(f"  {name:<12} {counts[name]:>7,}")
    print(f"Largest |z|: {table['largest |z|'].max():.2f}")
    print(f"\nExcel report: {path}")
    return path, dict(counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--r-functions", type=Path, default=DEFAULT_R_FUNCTIONS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--years", type=int, default=YEARS)
    args = parser.parse_args()
    _, counts = run_comparison(args.r_functions, args.output, args.years)
    return 1 if counts.get("UNEXPLAINED") else 0


if __name__ == "__main__":
    sys.exit(main())
