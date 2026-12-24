"""Backtests of the downsizing: full simulation against catfile, and the STEC."""

import math
from dataclasses import dataclass

import numpy as np

from multiline.severity.fitting import r_mean
from multiline.simulation.losses import r_quantile_type4, tvar_curves

DOWNSIZING_RETURN_PERIODS = [2, 3, 5, 7, 10, 11, 13, 14, 17, 20, 25, 33, 50, 100, 111, 125, 143, 167, 200, 250, 333,
                             500, 1000, 2000, 10000]       # R RP
CATFILE_RETURN_PERIODS = list(range(1, 1001)) + [2000]   # R tmp_RP
STEC_RETURN_PERIOD = 200


def r_sd(values):
    """R sd(): square root of the sum of squared deviations from R's mean, over n - 1."""
    values = np.asarray(values, dtype=float)
    deviations = values - r_mean(values)
    return float(np.sqrt(np.add.accumulate(deviations * deviations)[-1] / (len(values) - 1)))


def r_order_statistic(sample, return_periods, years):
    """R create_STEC_AEP_OEP_per_lob: sort(x, decreasing = TRUE)[ceiling(1 / RP * years)]."""
    ordered = np.sort(np.asarray(sample, dtype=float))[::-1]
    ranks = np.array([math.ceil(1 / rp * years) for rp in return_periods])
    return ordered[ranks - 1]


def catfile_curves(catfile, return_periods=CATFILE_RETURN_PERIODS):
    """{"AEP": (RPs, 1 + LoBs), "OEP": ...} of the catfile (R tmp_modelled_AEP_OEP)."""
    aep, oep = catfile.annual()
    return {name: np.column_stack([r_order_statistic(sample[:, column], return_periods, catfile.years)
                                   for column in range(sample.shape[1])])
            for name, sample in (("AEP", aep), ("OEP", oep))}


def catfile_tvar(catfile, return_periods=CATFILE_RETURN_PERIODS):
    """{"AEP": (RPs, 1 + LoBs), "OEP": ...}: TVaR of the catfile (mean of the years at and beyond each return period)."""
    return tvar_curves(catfile.annual(), catfile.years, return_periods)


def stec(catfile):
    """{column: (mean annual loss, AEP at RP 200, STEC)} of the catfile (R table_stec)."""
    aep, _ = catfile.annual()
    result = {}
    for column, name in enumerate(catfile.curve_names):
        mean = float(r_mean(aep[:, column]))
        aep_200 = float(r_order_statistic(aep[:, column], [STEC_RETURN_PERIOD], catfile.years)[0])
        result[name] = (mean, aep_200, aep_200 - mean)
    return result


def full_size_stec(result):
    """Same STEC on the full simulation (for comparison with the catfile)."""
    aep, _ = result.annual()
    values = {}
    for column, name in enumerate(result.curve_names):
        mean = float(r_mean(aep[:, column]))
        aep_200 = float(r_order_statistic(aep[:, column], [STEC_RETURN_PERIOD], result.years)[0])
        values[name] = (mean, aep_200, aep_200 - mean)
    return values


@dataclass(frozen=True)
class DownsizingRow:
    column: str
    curve: str          # AEP or OEP
    statistic: str      # "RP <n>", "mean" or "standard deviation"
    full_size: float
    catfile: float

    @property
    def gap(self):
        return self.catfile / self.full_size - 1.0 if self.full_size else (0.0 if not self.catfile else math.inf)


def downsizing_backtest(result, catfile):
    """Full simulation vs catfile, for the total and each LoB: AEP / OEP at R's return periods
    (quantile type 4, as R), mean and standard deviation."""
    full = dict(zip(("AEP", "OEP"), result.annual()))
    down = dict(zip(("AEP", "OEP"), catfile.annual()))
    probabilities = 1 - 1 / np.array(DOWNSIZING_RETURN_PERIODS, dtype=float)
    rows = []
    for name in catfile.curve_names:
        full_column, down_column = result.curve_names.index(name), catfile.curve_names.index(name)
        for curve in ("AEP", "OEP"):
            full_sample, down_sample = full[curve][:, full_column], down[curve][:, down_column]
            full_values = r_quantile_type4(full_sample, probabilities)
            down_values = r_quantile_type4(down_sample, probabilities)
            rows += [DownsizingRow(name, curve, f"RP {rp:g}", float(a), float(b))
                     for rp, a, b in zip(DOWNSIZING_RETURN_PERIODS, full_values, down_values)]
            rows.append(DownsizingRow(name, curve, "mean", float(r_mean(full_sample)), float(r_mean(down_sample))))
            rows.append(DownsizingRow(name, curve, "standard deviation", r_sd(full_sample), r_sd(down_sample)))
    return rows
