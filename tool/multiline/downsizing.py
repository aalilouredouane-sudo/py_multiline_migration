"""Downsizing of the simulation to the ReMetrica catfile, and its backtests.

Port of 3-random_loss_generator.R (downsizing step) and of
create_STEC_AEP_OEP_per_lob (3-random_loss_generatorfunctions.R):

  1. the simulated years are sorted by total AEP (ties kept in year order, as R's
     order()); one year in k is kept, k = simulated years / catfile years, starting with
     the k-th smallest and ending with the largest;
  2. the kept years are renumbered 1 to catfile years in their simulated order;
  3. the catfile holds the events of the kept years with a loss on at least one LoB,
     numbered from the first event ID of the peril; columns: Model_ID, Year, EventID,
     then the LoBs in the order of the correlation matrix file;
  4. backtests: total AEP before / after downsizing at R's return periods (R "Catfile
     downsizing step - AEP check"), and the STEC of the catfile: AEP at RP 200 minus the
     mean annual loss, the AEP / OEP at a return period RP being the ceiling(years / RP)-th
     largest annual loss of the catfile.

Differences with R, on purpose:
  * the STEC uses the number of catfile years of the run; R used 50,000 whatever the
    setting (BUG-009);
  * the downsizing backtest also covers the OEP and every LoB (R: total AEP only);
  * the number of events is checked against the event ID range of the peril (R had the
    check commented out).
"""

import math
from dataclasses import dataclass

import numpy as np

from multiline.calibration import r_mean
from multiline.simulation import TOTAL, r_quantile_type4, sequential_sums

MODEL_ID = "Local_MM_v.1"
DOWNSIZING_RETURN_PERIODS = [2, 3, 5, 7, 10, 11, 13, 14, 17, 20, 25, 33, 50, 100, 111, 125, 143, 167, 200, 250, 333,
                             500, 1000, 2000, 10000]       # R RP
CATFILE_RETURN_PERIODS = list(range(1, 1001)) + [2000]   # R tmp_RP
STEC_RETURN_PERIOD = 200


class CatfileError(Exception):
    """The catfile cannot be written (e.g. more events than event IDs)."""


@dataclass
class Catfile:
    lob_names: list            # catfile columns, order of the correlation matrix file
    years: int                 # catfile years
    kept_years: np.ndarray     # simulated year of each catfile year (1-based, increasing)
    event_years: np.ndarray    # catfile year of each event (1 to years)
    event_ids: np.ndarray
    losses: np.ndarray         # (events, LoBs)

    @property
    def events(self):
        return len(self.event_ids)

    @property
    def curve_names(self):
        return [TOTAL, *self.lob_names]

    def annual(self):
        """(AEP, OEP): (years, 1 + LoBs) arrays of the catfile, total in column 0."""
        values = np.column_stack([self.losses.sum(axis=1), self.losses])
        aep = np.zeros((self.years, values.shape[1]))
        oep = np.zeros((self.years, values.shape[1]))
        if self.events:
            starts = np.flatnonzero(np.r_[True, np.diff(self.event_years) != 0])
            rows = self.event_years[starts] - 1
            aep[rows] = sequential_sums(values, starts)
            oep[rows] = np.maximum.reduceat(values, starts, axis=0)
        return aep, oep


def kept_years(total_aep, catfile_years):
    """Simulated years kept in the catfile (1-based, increasing): R's l_order sub-sampling."""
    simulated_years = len(total_aep)
    if catfile_years > simulated_years or simulated_years % catfile_years:
        raise CatfileError(f"simulated years ({simulated_years:,}) must be a multiple of the catfile years "
                           f"({catfile_years:,})")
    step = simulated_years // catfile_years
    order = np.argsort(total_aep, kind="stable")           # R order(): ties in year order
    return np.sort(order[step - 1::step]) + 1               # ranks k, 2k, ..., n (1-based)


def build_catfile(result, catfile_years, first_event_id, last_event_id, lob_names=None):
    """Downsize a SimulationResult to the catfile (Catfile)."""
    lob_names = list(lob_names or result.lob_names)
    columns = [result.lob_names.index(name) for name in lob_names]
    aep, _ = result.annual()
    years = kept_years(aep[:, 0], catfile_years)
    position = np.searchsorted(years, result.event_years)
    position = np.minimum(position, len(years) - 1)
    in_catfile = years[position] == result.event_years
    losses = result.losses[in_catfile][:, columns]
    event_years = position[in_catfile] + 1
    with_loss = losses.sum(axis=1) > 0                       # R: rowSums > 0
    losses, event_years = losses[with_loss], event_years[with_loss]
    available = last_event_id - first_event_id + 1
    if len(losses) > available:
        raise CatfileError(f"{len(losses):,} catfile events but only {available:,} event IDs "
                           f"({first_event_id:,} to {last_event_id:,})")
    event_ids = first_event_id + np.arange(len(losses), dtype=np.int64)
    return Catfile(lob_names, catfile_years, years, event_years, event_ids, losses)


# ------------------------------------------------------------------------------------ backtests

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
