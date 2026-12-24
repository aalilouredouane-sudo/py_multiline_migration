"""Output files of a peril: its ReMetrica catfile in catfiles/, its tables (rows of the run tables
of details/) and its optional full-size catfile in details/<peril>/ (layout: common/layout.py).

Every CSV file uses "," as separator and "." as decimal mark. The ReMetrica catfile is
written exactly as R's write.csv wrote it (quoted header, quoted model ID, numbers with
15 significant digits in R's notation), so that it imports in ReMetrica as before.

Differences with R, on purpose:
  * one table per kind for the whole run (details/*.csv, columns entity and peril first) instead
    of one file per peril and per LoB; the table of a custom LoB is in calibration_custom_tables.csv
    (R named it after the current second, two custom LoBs calibrated in the same second sharing one
    table, BUG-008);
  * the frequency table also gives the variance (R wrote the Negative Binomial parameters only);
  * the fitting errors of every LoB are kept (R's global file was overwritten by each LoB);
  * no RData file (decision of the migration).
"""

import csv
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from multiline.common.layout import (CATFILES_DIR, CORRELATIONS_TABLE, CURVES_TABLE, CUSTOM_TABLE, DOWNSIZING_TABLE,
                                     FITS_TABLE, FREQUENCY_TABLE, SCENARIOS_TABLE, SEVERITY_TABLE,
                                     STEC_TABLE, YOY_CHANGES_TABLE, YOY_TABLE, peril_details_dir, table_path)
from multiline.downsizing.backtest import (CATFILE_RETURN_PERIODS, STEC_RETURN_PERIOD, catfile_curves, catfile_tvar,
                                           downsizing_backtest, full_size_stec, stec)
from multiline.downsizing.catfile import CATFILE_KEY_COLUMNS, EVENT_ID_COLUMN, MODEL_ID, YEAR_COLUMN
from multiline.frequency.laws import NEGATIVE_BINOMIAL
from multiline.inputs.checks import catfile_name
from multiline.severity.laws import Custom
from multiline.simulation.losses import CURVE_RETURN_PERIODS, TOTAL, curves, tvar_curves
from multiline.yoy.steps import REPORTED_RETURN_PERIODS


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
    header = ",".join(f'"{name}"' for name in [*CATFILE_KEY_COLUMNS, *catfile.lob_names])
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
    """Every simulated event: YEAR, EVENTID (1 to events), LoBs, Total_Loss (R fwrite)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = [result.lob_names.index(name) for name in lob_names]
    with open(path, "w", newline="", encoding="utf-8") as handle:
        handle.write(",".join([YEAR_COLUMN, EVENT_ID_COLUMN, *lob_names, TOTAL]) + CATFILE_EOL)
        for event, (year, losses) in enumerate(zip(result.event_years, result.losses), start=1):
            values = losses[columns]
            cells = [str(int(year)), str(event), *(r_number(x) for x in values), r_number(values.sum())]
            handle.write(",".join(cells) + CATFILE_EOL)
    return path


# ------------------------------------------------------------------------------- tables of details/

KEY_COLUMNS = ["entity", "peril"]
SEVERITY_PARAMETERS = 3        # most ReMetrica parameters of a law
TABLE_COLUMNS = {
    FREQUENCY_TABLE: ["distribution", "mean", "variance", "nb_r", "nb_p"],
    SEVERITY_TABLE: ["lob", "distribution"] + [f"{kind}_{n}" for n in range(1, SEVERITY_PARAMETERS + 1)
                                               for kind in ("parameter", "value")],
    FITS_TABLE: ["lob", "law", "used", "status", "method", "fitting_error", "rank", "message"],
    CUSTOM_TABLE: ["lob", "percentile", "loss"],
    SCENARIOS_TABLE: ["lob", "check", "return_period", "target_loss", "exact_loss", "simulated_loss", "gap",
                      "simulated_return_period", "z_score", "band_low_95", "band_high_95"],
    CORRELATIONS_TABLE: ["lob_1", "lob_2", "input", "simulated", "difference"],
    DOWNSIZING_TABLE: ["column", "curve", "statistic", "full_size", "catfile", "gap"],
    CURVES_TABLE: ["column", "RP", "full_size_AEP", "full_size_OEP", "catfile_AEP", "catfile_OEP",
                   "full_size_TVaR_AEP", "full_size_TVaR_OEP", "catfile_TVaR_AEP", "catfile_TVaR_OEP"],
    STEC_TABLE: ["column", "catfile_mean", "catfile_aep_200", "catfile_stec", "full_size_mean", "full_size_aep_200",
                 "full_size_stec", "catfile_tvar_aep_200", "full_size_tvar_aep_200"],
}
TABLES = list(TABLE_COLUMNS) + [YOY_TABLE, YOY_CHANGES_TABLE]     # order of the files in details/
# curves.csv puts both curves side by side: the full simulation and the catfile use the same return periods
assert [float(rp) for rp in CATFILE_RETURN_PERIODS] == CURVE_RETURN_PERIODS.tolist()


def frequency_rows(frequency):
    nb = [frequency.r, frequency.p] if frequency.distribution == NEGATIVE_BINOMIAL else [None, None]
    return [[frequency.distribution, frequency.mean, frequency.variance, *nb]]


def severity_rows(calibration):
    """Law and ReMetrica parameters of each calibrated LoB (R: one Severity_<LoB>.csv per LoB)."""
    rows = []
    for lob in calibration.lobs.values():
        severity = lob.severity
        if severity is None:
            continue
        if isinstance(severity, Custom):
            parameters = {"table": f"{CUSTOM_TABLE}.csv"}
        else:
            parameters = severity.remetrica_parameters()
        cells = [cell for item in parameters.items() for cell in item]
        rows.append([lob.name, severity.remetrica_name, *cells,
                     *[None] * (2 * SEVERITY_PARAMETERS - len(cells))])
    return rows


def custom_table_rows(calibration):
    return [[lob.name, percentile, loss] for lob in calibration.lobs.values() if isinstance(lob.severity, Custom)
            for percentile, loss in zip(lob.severity.percentiles, lob.severity.losses)]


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


def scenario_rows(backtest):
    return [[row.lob, row.kind, row.return_period, row.target_loss, row.exact_loss, row.simulated_loss, row.gap,
             row.simulated_return_period, row.z_score, row.band_low, row.band_high] for row in backtest]


def correlation_rows(peril, normal_correlation, names):
    """Input correlation of the normal variates against the simulated one (R correl. check);
    names: LoBs in simulation order."""
    rows = []
    for i, first in enumerate(names):
        for j in range(i + 1, len(names)):
            second = names[j]
            target = float(peril.correlation.loc[first, second])
            simulated = float(normal_correlation[i, j])
            rows.append([first, second, target, simulated, simulated - target])
    return rows


CHART_POINTS = 200               # log-spaced points of the AEP / OEP curves (curves.csv and the reports)


def chart_return_periods():
    """Return periods of the AEP / OEP curves of curves.csv and of the reports: about 130 integers from 1 to
    1,000, log spaced (CHART_POINTS before removing the duplicates), the return periods of the reports
    (RP 200 included) and 2,000."""
    grid = np.round(np.geomspace(1, 1000, CHART_POINTS)).astype(int)
    return sorted({int(rp) for rp in grid} | set(REPORTED_RETURN_PERIODS) | {2000})


def curve_rows(figures):
    """AEP and OEP and their TVaR, full simulation and catfile, column by column (catfile order), at the
    return periods of the charts (every return period from 1 to 1,000 would be 1,001 rows per column)."""
    full, down = figures.full_in_catfile_order(), figures.catfile_curves
    full_tvar, down_tvar = figures.full_in_catfile_order(figures.full_tvar), figures.catfile_tvar
    position = {int(rp): i for i, rp in enumerate(CATFILE_RETURN_PERIODS)}
    rows = [position[rp] for rp in chart_return_periods()]
    return [[column, CATFILE_RETURN_PERIODS[i], full["AEP"][i, c], full["OEP"][i, c], down["AEP"][i, c],
             down["OEP"][i, c], full_tvar["AEP"][i, c], full_tvar["OEP"][i, c], down_tvar["AEP"][i, c],
             down_tvar["OEP"][i, c]] for c, column in enumerate(figures.catfile_columns) for i in rows]


def stec_rows(figures):
    tvar = figures.tvar_200()
    return [[name, *figures.catfile_stec[name], *figures.full_stec[name], tvar[name]["catfile"], tvar[name]["full"]]
            for name in figures.catfile_stec]


def peril_tables(peril, calibration, backtest, figures, lob_names):
    """Rows of every table of details/ for one downsized peril, without the key columns."""
    return {
        FREQUENCY_TABLE: frequency_rows(calibration.frequency),
        SEVERITY_TABLE: severity_rows(calibration),
        FITS_TABLE: fitting_error_rows(calibration),
        CUSTOM_TABLE: custom_table_rows(calibration),
        SCENARIOS_TABLE: scenario_rows(backtest),
        CORRELATIONS_TABLE: correlation_rows(peril, figures.normal_correlation, lob_names),
        DOWNSIZING_TABLE: [[r.column, r.curve, r.statistic, r.full_size, r.catfile, r.gap] for r in figures.downsizing],
        CURVES_TABLE: curve_rows(figures),
        STEC_TABLE: stec_rows(figures),
    }


def write_run_tables(output_dir, peril_rows, yoy_columns=None):
    """Write the tables of details/: one file per table, the rows of every peril in turn.

    peril_rows: [(entity, peril, {table: rows})] in the order of the perils; yoy_columns: {table: header}
    of the year-on-year tables (written only when given). A table is written when one peril at least
    has it (even without rows). Returns the paths written."""
    columns = {**TABLE_COLUMNS, **(yoy_columns or {})}
    paths = []
    for table in TABLES:
        if table not in columns or not any(table in tables for _, _, tables in peril_rows):
            continue
        rows = ([entity, peril, *row] for entity, peril, tables in peril_rows for row in tables.get(table, ()))
        paths.append(write_csv(table_path(output_dir, table), KEY_COLUMNS + columns[table], rows))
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
    full_tvar: dict            # {"AEP", "OEP"}: TVaR at CURVE_RETURN_PERIODS, simulation column order
    catfile_tvar: dict         # {"AEP", "OEP"}: TVaR at CATFILE_RETURN_PERIODS, catfile column order

    def full_in_catfile_order(self, values=None):
        """Curves of the full simulation (default: AEP / OEP) with the columns in the catfile order."""
        order = [self.full_columns.index(name) for name in self.catfile_columns]
        return {curve: array[:, order] for curve, array in (values or self.full_curves).items()}

    def tvar_200(self):
        """{column: {"catfile", "full"}}: TVaR of the AEP at RP 200 (mean of the worst 0.5 % of years)."""
        row = CATFILE_RETURN_PERIODS.index(STEC_RETURN_PERIOD)
        full = self.full_in_catfile_order(self.full_tvar)["AEP"]
        return {column: {"catfile": float(self.catfile_tvar["AEP"][row, c]), "full": float(full[row, c])}
                for c, column in enumerate(self.catfile_columns)}


def compute_figures(result, catfile):
    return PerilFigures(curves(result), result.curve_names, catfile_curves(catfile), catfile.curve_names,
                        downsizing_backtest(result, catfile), stec(catfile), full_size_stec(result),
                        result.normal_correlation, tvar_curves(result.annual(), result.years), catfile_tvar(catfile))


def write_peril_outputs(output_dir, name, peril, calibration, result, backtest, catfile, settings):
    """Write the files of a downsized peril: its catfile (catfiles/) and its optional full-size catfile
    (details/<peril>/). Returns (PerilFigures, rows of its tables of details/)."""
    figures = compute_figures(result, catfile)
    output_dir = Path(output_dir)
    write_remetrica_catfile(output_dir / CATFILES_DIR / catfile_name(peril.parameters), catfile)
    folder = peril_details_dir(output_dir, name)
    if settings.full_size_catfile:
        write_full_size_catfile(folder / full_size_catfile_name(peril.parameters), result, catfile.lob_names)
    return figures, peril_tables(peril, calibration, backtest, figures, result.lob_names)
