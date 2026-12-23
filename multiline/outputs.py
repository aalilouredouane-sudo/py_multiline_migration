"""Output files of a peril and of the run.

<output>/<run>/
    summary.xlsx                       one row per peril, STEC, every issue
    <peril folder>/
        calibration/  frequency.csv, Severity_<LoB>.csv (+ Severity_<LoB>_table.csv for a
                      custom LoB), fitting_errors.csv
        backtests/    scenarios.csv, correlations.csv, aep_oep_full_size.csv,
                      aep_oep_catfile.csv, downsizing.csv, stec.csv
        catfile/      ReMetrica catfile (R name and format), optional full-size catfile
        plots/        AEP / OEP of the full simulation and of the catfile (optional)

Every CSV file uses "," as separator and "." as decimal mark. The ReMetrica catfile is
written exactly as R's write.csv wrote it (quoted header, quoted model ID, numbers with
15 significant digits in R's notation), so that it imports in ReMetrica as before.

Differences with R, on purpose:
  * the table of a custom LoB is written next to its Severity file, under a name of its
    own and referenced by that relative name; R named it after the current second (two
    custom LoBs calibrated in the same second shared one table, BUG-008) and wrote an
    absolute path;
  * frequency.csv also gives the variance (R wrote the Negative Binomial parameters only);
  * fitting_errors.csv holds every LoB (R's global file was overwritten by each LoB);
  * no RData file (decision of the migration).
"""

import csv
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from multiline.checks import catfile_name, peril_status
from multiline.distributions import Custom
from multiline.downsizing import (CATFILE_RETURN_PERIODS, MODEL_ID, catfile_curves, downsizing_backtest,
                                  full_size_stec, stec)
from multiline.frequency import NEGATIVE_BINOMIAL
from multiline.simulation import CURVE_RETURN_PERIODS, TOTAL, curves

CALIBRATION_DIR = "calibration"
BACKTESTS_DIR = "backtests"
CATFILE_DIR = "catfile"
PLOTS_DIR = "plots"
SNAPSHOT_DIR = "inputs_snapshot"        # copy of the input folder in the run folder
STEC_FILE = "stec.csv"
SUMMARY_FILE = "summary.xlsx"


# ------------------------------------------------------------------------------- number format

def r_number(value):
    """Number as R's as.character / write.csv writes it: 15 significant digits, fixed or
    scientific notation, whichever is shorter (fixed on a tie)."""
    value = float(value)
    if value == 0:
        return "0"
    if not math.isfinite(value):
        return "NA" if math.isnan(value) else ("Inf" if value > 0 else "-Inf")
    reference = float(f"{value:.14e}")
    digits = next(d for d in range(1, 16) if float(f"{value:.{d - 1}e}") == reference)
    scientific = f"{value:.{digits - 1}e}"
    mantissa, exponent = scientific.split("e")
    exponent = int(exponent)
    scientific = f"{mantissa}e{'-' if exponent < 0 else '+'}{abs(exponent):02d}"
    fixed = f"{value:.{max(0, digits - 1 - exponent)}f}"
    return fixed if len(fixed) <= len(scientific) else scientific


def _value(value):
    """Plain CSV cell: full precision for floats, as is otherwise."""
    if isinstance(value, (float, np.floating)):
        return repr(float(value)) if math.isfinite(value) else ("" if math.isnan(value) else str(float(value)))
    if isinstance(value, np.integer):
        return int(value)
    return value


def write_csv(path, header, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        for row in rows:
            writer.writerow([_value(value) for value in row])
    return path


# ------------------------------------------------------------------------------- catfiles

# Line ending of the catfiles: Windows (CRLF), as R wrote them on the entities' PCs (decision of 2026-12-22).
# The other CSV files use the csv module default, also CRLF.
CATFILE_EOL = "\r\n"


def write_remetrica_catfile(path, catfile):
    """ReMetrica catfile in R's write.csv format (row.names = FALSE), Windows line endings."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    header = ",".join(f'"{name}"' for name in ["Model_ID", "Year", "EventID", *catfile.lob_names])
    with open(path, "w", newline="", encoding="utf-8") as handle:
        handle.write(header + CATFILE_EOL)
        for year, event_id, losses in zip(catfile.event_years, catfile.event_ids, catfile.losses):
            cells = [f'"{MODEL_ID}"', str(int(year)), str(int(event_id)), *(r_number(x) for x in losses)]
            handle.write(",".join(cells) + CATFILE_EOL)
    return path


def full_size_catfile_name(parameters):
    """R name of the full-size catfile, without the legal entity."""
    return (f"Ren{parameters.target_year}_{parameters.entity_code}_{parameters.peril_code}_"
            f"{parameters.currency_code}_{parameters.zone_code}_fullsize_catfile.csv")


def write_full_size_catfile(path, result, lob_names):
    """Every simulated event: Year, EventID (1 to events), LoBs, Total_Loss (R fwrite)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = [result.lob_names.index(name) for name in lob_names]
    with open(path, "w", newline="", encoding="utf-8") as handle:
        handle.write(",".join(["Year", "EventID", *lob_names, TOTAL]) + CATFILE_EOL)
        for event, (year, losses) in enumerate(zip(result.event_years, result.losses), start=1):
            values = losses[columns]
            cells = [str(int(year)), str(event), *(r_number(x) for x in values), r_number(values.sum())]
            handle.write(",".join(cells) + CATFILE_EOL)
    return path


# ------------------------------------------------------------------------------- calibration

def write_frequency(path, frequency):
    header, row = ["Distribution", "Mean", "Variance"], [frequency.distribution, frequency.mean, frequency.variance]
    if frequency.distribution == NEGATIVE_BINOMIAL:
        header += ["Param.NB.r.r", "Param.NB.p.p"]   # R column names
        row += [frequency.r, frequency.p]
    return write_csv(path, header, [row])


def severity_table_name(lob):
    return f"Severity_{lob}_table.csv"


def write_severity(folder, lob, severity):
    """Severity_<LoB>.csv with the ReMetrica parameters (R write.distr); for a custom LoB,
    the table (percentile, loss; no header, as R) in its own file, referenced by name."""
    folder = Path(folder)
    if isinstance(severity, Custom):
        table = folder / severity_table_name(lob)
        table.parent.mkdir(parents=True, exist_ok=True)
        with open(table, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            for percentile, loss in zip(severity.percentiles, severity.losses):
                writer.writerow([_value(percentile), _value(loss)])
        return write_csv(folder / f"Severity_{lob}.csv", ["Distribution", "filename"],
                         [[severity.remetrica_name, table.name]])
    parameters = severity.remetrica_parameters()
    return write_csv(folder / f"Severity_{lob}.csv", ["Distribution", *parameters],
                     [[severity.remetrica_name, *parameters.values()]])


def fitting_error_rows(calibration):
    rows = []
    for lob in calibration.lobs.values():
        if not lob.fits:
            used = lob.severity is not None
            rows.append([lob.name, lob.chosen_law.value, "yes", "ok" if used else "failed", "", "", "", ""])
            continue
        ok_fits = sorted((fit for fit in lob.fits.values() if fit.ok), key=lambda fit: fit.error)
        rank = {fit.law: position for position, fit in enumerate(ok_fits, start=1)}
        for law, fit in lob.fits.items():
            rows.append([lob.name, law.value, "yes" if law is lob.chosen_law else "no",
                         "ok" if fit.ok else "failed", fit.method, fit.rounded_error if fit.ok else math.nan,
                         rank.get(law, ""), fit.message])
    return rows


def write_calibration(folder, calibration):
    folder = Path(folder)
    write_frequency(folder / "frequency.csv", calibration.frequency)
    for lob in calibration.lobs.values():
        if lob.severity is not None:
            write_severity(folder, lob.name, lob.severity)
    write_csv(folder / "fitting_errors.csv",
              ["lob", "law", "chosen", "status", "method", "fitting_error", "rank", "message"],
              fitting_error_rows(calibration))


# ------------------------------------------------------------------------------- backtests

def write_scenarios(path, backtest):
    header = ["lob", "check", "return_period", "target_loss", "exact_loss", "simulated_loss", "gap",
              "simulated_return_period", "z_score", "band_low_95", "band_high_95"]
    return write_csv(path, header, [[row.lob, row.kind, row.return_period, row.target_loss, row.exact_loss,
                                     row.simulated_loss, row.gap, row.simulated_return_period, row.z_score,
                                     row.band_low, row.band_high] for row in backtest])


def write_correlations(path, peril, result):
    """Input correlation of the normal variates against the simulated one (R correl. check)."""
    rows = []
    names = result.lob_names
    for i, first in enumerate(names):
        for j in range(i + 1, len(names)):
            second = names[j]
            target = float(peril.correlation.loc[first, second])
            simulated = float(result.normal_correlation[i, j])
            rows.append([first, second, target, simulated, simulated - target])
    return write_csv(path, ["lob_1", "lob_2", "input", "simulated", "difference"], rows)


def write_curves(path, curve_values, return_periods, column_names):
    rows = []
    for curve in ("AEP", "OEP"):
        for position, rp in enumerate(return_periods):
            rows.append([curve, rp, *curve_values[curve][position]])
    return write_csv(path, ["curve", "RP", *column_names], rows)


def write_downsizing(path, rows):
    return write_csv(path, ["column", "curve", "statistic", "full_size", "catfile", "gap"],
                     [[r.column, r.curve, r.statistic, r.full_size, r.catfile, r.gap] for r in rows])


def write_stec(path, catfile_stec, full_stec):
    rows = [[name, *catfile_stec[name], *full_stec[name]] for name in catfile_stec]
    return write_csv(path, ["column", "catfile_mean", "catfile_aep_200", "catfile_stec",
                            "full_size_mean", "full_size_aep_200", "full_size_stec"], rows)


# ------------------------------------------------------------------------------- plots

FULL_SIZE_COLOR = "#257de0"   # categorical slot 1
CATFILE_COLOR = "#f47230"     # categorical slot 2


def write_plots(folder, full_curves, down_curves, column_names):
    """One PNG per column (total and LoBs): AEP and OEP, full simulation against catfile."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    full_rp = np.asarray(CURVE_RETURN_PERIODS, dtype=float)
    down_rp = np.asarray(CATFILE_RETURN_PERIODS, dtype=float)
    paths = []
    for column, name in enumerate(column_names):
        figure, axes = plt.subplots(1, 2, figsize=(11, 4.2), sharey=True)
        for axis, curve in zip(axes, ("AEP", "OEP")):
            axis.plot(full_rp, full_curves[curve][:, column] / 1e6, color=FULL_SIZE_COLOR, linewidth=2,
                      label="full simulation")
            axis.plot(down_rp, down_curves[curve][:, column] / 1e6, color=CATFILE_COLOR, linewidth=2,
                      label="catfile")
            axis.set_xscale("log")
            axis.set_title(curve, color="#191919")
            axis.set_xlabel("return period (years)", color="#666666")
            axis.grid(True, which="major", color="#e6e6e6", linewidth=0.8)
            for side in ("top", "right"):
                axis.spines[side].set_visible(False)
            for side in ("left", "bottom"):
                axis.spines[side].set_color("#bbbbbb")
            axis.tick_params(colors="#666666")
        axes[0].set_ylabel("loss (millions)", color="#666666")
        axes[0].legend(frameon=False)
        figure.suptitle(name, color="#191919")
        figure.tight_layout()
        path = folder / f"aep_oep_{name}.png"
        figure.savefig(path, dpi=110)
        plt.close(figure)
        paths.append(path)
    return paths


# ------------------------------------------------------------------------------- one peril

@dataclass
class PerilFigures:
    """Figures of a downsized peril, computed once for the output files and the reports."""
    full_curves: dict          # {"AEP", "OEP"}: (CURVE_RETURN_PERIODS, 1 + LoBs), simulation column order
    full_columns: list         # TOTAL then the LoBs, simulation order (by name)
    catfile_curves: dict       # {"AEP", "OEP"}: (CATFILE_RETURN_PERIODS, 1 + LoBs), catfile column order
    catfile_columns: list      # TOTAL then the LoBs, catfile order (correlation matrix file)
    downsizing: list           # DownsizingRow
    catfile_stec: dict         # {column: (mean, AEP 200, STEC)}
    full_stec: dict
    normal_correlation: np.ndarray   # simulated correlation of the normal variates (simulation order)

    def full_in_catfile_order(self):
        order = [self.full_columns.index(name) for name in self.catfile_columns]
        return {curve: values[:, order] for curve, values in self.full_curves.items()}


def compute_figures(result, catfile):
    return PerilFigures(curves(result), result.curve_names, catfile_curves(catfile), catfile.curve_names,
                        downsizing_backtest(result, catfile), stec(catfile), full_size_stec(result),
                        result.normal_correlation)


def write_peril_outputs(folder, peril, calibration, result, backtest, catfile, settings, figures=None):
    """Write every output file of a downsized peril. Returns its PerilFigures."""
    figures = figures or compute_figures(result, catfile)
    folder = Path(folder)
    write_calibration(folder / CALIBRATION_DIR, calibration)

    backtests = folder / BACKTESTS_DIR
    write_scenarios(backtests / "scenarios.csv", backtest)
    write_correlations(backtests / "correlations.csv", peril, result)
    write_curves(backtests / "aep_oep_full_size.csv", figures.full_curves, CURVE_RETURN_PERIODS, figures.full_columns)
    write_curves(backtests / "aep_oep_catfile.csv", figures.catfile_curves, CATFILE_RETURN_PERIODS,
                 figures.catfile_columns)
    write_downsizing(backtests / "downsizing.csv", figures.downsizing)
    write_stec(backtests / STEC_FILE, figures.catfile_stec, figures.full_stec)

    write_remetrica_catfile(folder / CATFILE_DIR / catfile_name(peril.parameters), catfile)
    if settings.full_size_catfile:
        write_full_size_catfile(folder / CATFILE_DIR / full_size_catfile_name(peril.parameters), result,
                                catfile.lob_names)
    if settings.plots:
        write_plots(folder / PLOTS_DIR, figures.full_in_catfile_order(), figures.catfile_curves,
                    figures.catfile_columns)
    return figures


# ------------------------------------------------------------------------------- run summary

def yoy_summary_rows(perils, details, previous_year):
    """Rows of the YoY sheet of summary.xlsx: one per peril with a previous year, total STEC of N-1
    published, method effect, effect of each step, N; status of the analysis."""
    from multiline.yoy import PUBLISHED, STEPS
    rows = []
    for name in perils:
        if name not in previous_year.logs:
            continue
        log = previous_year.logs[name]
        result = details.get(name, {}).get("yoy")
        matched = previous_year.perils.get(name)
        row = {"peril": name, "previous year peril": matched.name if matched else None,
               "status": "ERROR" if log.has_errors else "WARNING" if log.warnings else "OK"}
        if result is not None:
            first = result.steps[0]
            row["N-1 published STEC"] = first.value(TOTAL, "stec") if first.step is PUBLISHED else None
            for step_id, effect in result.effects():
                row["method effect" if step_id == "0b" else f"step {step_id}"] = effect
            row["N-1 recomputed STEC"] = result.step("0b").value(TOTAL, "stec")
            row["N STEC"] = result.steps[-1].value(TOTAL, "stec")
            row["steps computed"] = " ".join(step.step.id for step in result.steps if step.computed)
            row["seconds"] = round(result.seconds, 3)
        row["problems"] = "; ".join(f"[{issue.code}] {issue.message}" for issue in log.issues) or None
        rows.append(row)
    columns = (["peril", "previous year peril", "status", "N-1 published STEC", "method effect", "N-1 recomputed STEC"]
               + [f"step {step.id}" for step in STEPS[1:]] + ["N STEC", "steps computed", "seconds", "problems"])
    return rows, columns


def write_summary(path, run_log, perils, details, previous_year=None):
    """summary.xlsx: Perils (one row each), STEC (catfile, per column), Issues; YoY (one row per
    peril) when a previous year is set.

    details: {peril name: dict(frequency, events, catfile_events, catfile, stec, full_stec, yoy)};
    previous_year: PreviousYearInputs or None.
    """
    import pandas as pd

    peril_rows, stec_rows, issue_rows = [], [], []
    for name, (peril, log) in perils.items():
        info = details.get(name, {})
        total = info.get("stec", {}).get(TOTAL, (math.nan,) * 3)
        frequency = info.get("frequency")
        peril_rows.append({
            "peril": name,
            "status": peril_status(peril, log),
            "LoBs": len(peril.lobs) if peril else None,
            "frequency": frequency.distribution if frequency else None,
            "frequency mean": frequency.mean if frequency else None,
            "simulated events": info.get("events"),
            "catfile events": info.get("catfile_events"),
            "catfile": info.get("catfile"),
            "mean annual loss (catfile)": total[0],
            "AEP 200 (catfile)": total[1],
            "STEC (catfile)": total[2],
            "errors": len(log.errors),
            "warnings": len(log.warnings),
        })
        full = info.get("full_stec", {})
        for column, values in info.get("stec", {}).items():
            full_values = full.get(column, (math.nan,) * 3)
            stec_rows.append({"peril": name, "column": column, "mean annual loss": values[0],
                              "AEP 200": values[1], "STEC": values[2],
                              "STEC full simulation": full_values[2]})
    logs = [("(run)", run_log), *((name, log) for name, (_, log) in perils.items())]
    if previous_year is not None:
        logs += [("(year-on-year)", previous_year.run_log), *((f"{name} (year-on-year)", log)
                                                              for name, log in previous_year.logs.items())]
    for owner, log in logs:
        for issue in log.issues:
            issue_rows.append({"peril": owner, "severity": issue.severity, "code": issue.code, "file": issue.file,
                               "location": issue.location, "message": issue.message, "hint": issue.hint})

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    sheets = {
        "Perils": pd.DataFrame(peril_rows),
        "STEC": pd.DataFrame(stec_rows, columns=["peril", "column", "mean annual loss", "AEP 200", "STEC",
                                                  "STEC full simulation"]),
        "Issues": pd.DataFrame(issue_rows, columns=["peril", "severity", "code", "file", "location", "message",
                                                    "hint"]),
    }
    if previous_year is not None:
        rows, columns = yoy_summary_rows(perils, details, previous_year)
        sheets["YoY"] = pd.DataFrame(rows, columns=columns)
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        for sheet, frame in sheets.items():
            frame.to_excel(writer, sheet_name=sheet, index=False)
            worksheet = writer.sheets[sheet]
            for cells in worksheet.columns:
                width = max(len(str(cell.value)) if cell.value is not None else 0 for cell in cells)
                worksheet.column_dimensions[cells[0].column_letter].width = min(60, max(10, width + 2))
            worksheet.freeze_panes = "A2"
    return path

