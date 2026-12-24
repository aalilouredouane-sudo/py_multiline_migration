"""Event losses of a peril (Gaussian copula, miss factors, PML), its annual AEP / OEP and its
simulated curves (R type 4 quantiles)."""

import math
import time
from dataclasses import dataclass, field

import numpy as np
from scipy.special import ndtr, ndtri

from multiline.simulation.copula import copula_factor
from multiline.simulation.random_streams import (RandomStreams, STREAM_COUNTS, STREAM_MISS, STREAM_SEVERITY, lob_key,
                                                 peril_seed, simulate_counts)

TOTAL = "Total_Loss"
CHUNK_EVENTS = 250_000                      # events simulated at once (bounded memory)
CURVE_RETURN_PERIODS = np.r_[np.arange(1, 1001), 2000].astype(float)   # R RP2


def sequential_sums(values, starts):
    """Sum of the rows of each group (groups start at `starts`), added one by one in row order.

    R (data.table sum by year) adds the events of a year in their order; np.add.reduceat
    does not always, which changes the last bit of some annual losses. Vectorised over
    the groups: step k adds the k-th row of every group that has one.
    """
    ends = np.r_[starts[1:], len(values)]
    sizes = ends - starts
    sums = values[starts].copy()
    for k in range(1, int(sizes.max()) if len(sizes) else 0):
        groups = np.flatnonzero(sizes > k)
        sums[groups] += values[starts[groups] + k]
    return sums


@dataclass
class SimulationResult:
    lob_names: list
    years: int
    event_years: np.ndarray          # year of each event (1 to years), increasing
    losses: np.ndarray               # (events, LoBs): loss of each LoB, 0 when the event misses it
    normal_correlation: np.ndarray   # simulated correlation of the normal variates (R correl. check)
    copula_method: str
    seconds: float
    _annual: dict = field(default_factory=dict, repr=False)

    @property
    def events(self):
        return len(self.event_years)

    @property
    def curve_names(self):
        """Columns of the annual samples: total first, as R."""
        return [TOTAL, *self.lob_names]

    @property
    def total(self):
        return self.losses.sum(axis=1)

    def annual(self):
        """(AEP sample, OEP sample): (years, 1 + LoBs) arrays, total in column 0."""
        if not self._annual:
            values = np.column_stack([self.total, self.losses]) if self.events else np.zeros((0, 1 + len(self.lob_names)))
            aep = np.zeros((self.years, values.shape[1]))
            oep = np.zeros((self.years, values.shape[1]))
            if self.events:
                starts = np.flatnonzero(np.r_[True, np.diff(self.event_years) != 0])
                rows = self.event_years[starts] - 1
                aep[rows] = sequential_sums(values, starts)
                oep[rows] = np.maximum.reduceat(values, starts, axis=0)
            self._annual.update(aep=aep, oep=oep)
        return self._annual["aep"], self._annual["oep"]


def simulate_peril(peril, calibration, years, seed=None, chunk_events=CHUNK_EVENTS, reuse=None):
    """Simulate `years` years of events of a calibrated peril (all LoBs have a severity).

    Random numbers at fixed addresses (RandomStreams): the result does not depend on chunk_events.
    reuse = (SimulationResult, LoB names): losses of these LoBs copied from that result instead of
    recomputed (year-on-year steps that change some LoBs only). The caller guarantees that these LoBs
    have the same severity, miss factor and PML, and the peril the same frequency, LoBs and correlation;
    the copy is then identical to a recomputation. Ignored when the events differ.
    """
    started = time.perf_counter()
    streams = RandomStreams(seed if seed is not None else peril_seed(peril.parameters))
    names = peril.lob_names
    lobs = [calibration.lobs[name] for name in names]
    hit_probability = np.array([1.0 - peril.lobs[name].miss_factor for name in names])
    pml = np.array([peril.lobs[name].pml for name in names])
    copula = copula_factor(peril.correlation.loc[names, names].to_numpy())
    # LoBs correlated at 1 share one variate: the one of the first LoB of their group
    first = [int(np.flatnonzero(copula.columns == column)[0]) for column in range(copula.factor.shape[1])]
    severity_keys = [lob_key(names[index]) for index in first]
    miss_keys = [lob_key(name) for name in names]

    year_numbers = np.arange(1, years + 1, dtype=np.int64)
    counts = simulate_counts(calibration.frequency, streams.year_uniforms(STREAM_COUNTS, year_numbers))
    event_years = np.repeat(year_numbers, counts)
    ranks = np.arange(len(event_years), dtype=np.int64) - np.repeat(np.cumsum(counts) - counts, counts)
    losses = np.zeros((len(event_years), len(names)))
    copied = set()
    if reuse is not None:
        base, kept = reuse
        if np.array_equal(base.event_years, event_years) and list(base.lob_names) == list(names):
            copied = {names.index(name) for name in kept}
            for index in copied:
                losses[:, index] = base.losses[:, index]
    sums = np.zeros(len(names))
    products = np.zeros((len(names), len(names)))
    for start in range(0, len(event_years), chunk_events):
        stop = min(start + chunk_events, len(event_years))
        chunk_years, chunk_ranks = event_years[start:stop], ranks[start:stop]
        variates = ndtri(streams.lob_uniforms(streams.event_states(STREAM_SEVERITY, chunk_years, chunk_ranks),
                                              severity_keys))
        normals = (variates @ copula.factor.T)[:, copula.columns]
        hits = streams.lob_uniforms(streams.event_states(STREAM_MISS, chunk_years, chunk_ranks),
                                    miss_keys) < hit_probability
        sums += normals.sum(axis=0)
        products += normals.T @ normals
        levels = ndtr(normals)
        for index, lob in enumerate(lobs):
            if index in copied:
                continue
            hit = hits[:, index]
            losses[start:stop, index][hit] = np.minimum(lob.severity.quantile(levels[hit, index]), pml[index])
    return SimulationResult(names, years, event_years, losses, _correlation(sums, products, len(event_years)),
                            copula.method, time.perf_counter() - started)


def _correlation(sums, products, count):
    if count < 2:
        return np.full_like(products, np.nan)
    mean = sums / count
    covariance = (products - count * np.outer(mean, mean)) / (count - 1)
    scale = np.sqrt(np.diag(covariance))
    return covariance / np.outer(scale, scale)


def r_quantile_type4(sample, probabilities):
    """R quantile(x, probs, type = 4): linear interpolation of the empirical cdf (same steps as R)."""
    values = np.sort(np.asarray(sample, dtype=float))
    probabilities = np.asarray(probabilities, dtype=float)
    size = len(values)
    fuzz = 4 * np.finfo(float).eps
    position = probabilities * size
    j = np.floor(position + fuzz).astype(np.int64)
    h = position - j
    h[np.abs(h) < fuzz] = 0.0
    padded = np.r_[values[0], values[0], values, values[-1], values[-1]]
    low, high = padded[j + 1], padded[j + 2]      # R x[j + 2], x[j + 3] (1-based)
    result = low.copy()
    result[h == 1] = high[h == 1]
    other = (h > 0) & (h < 1) & (low != high)
    result[other] = ((1 - h) * low + h * high)[other]
    return result


def tail_means(sample, return_periods, years):
    """TVaR at each return period: mean of the ceiling(years / RP) largest values of the sample, i.e. of the
    annual losses at and beyond the order statistic that gives the loss at that return period (R
    create_STEC_AEP_OEP_per_lob). At RP 1, the mean of every year."""
    ordered = np.sort(np.asarray(sample, dtype=float))[::-1]
    sums = np.cumsum(ordered)
    counts = np.array([math.ceil(1 / rp * years) for rp in return_periods])
    return sums[counts - 1] / counts


def tvar_curves(annual, years, return_periods=CURVE_RETURN_PERIODS):
    """{"AEP": (RPs, 1 + LoBs), "OEP": ...}: TVaR of the annual aggregate loss and of the largest event loss
    of a year; annual = (AEP sample, OEP sample) as SimulationResult.annual() gives them."""
    return {name: np.column_stack([tail_means(sample[:, column], return_periods, years)
                                   for column in range(sample.shape[1])])
            for name, sample in zip(("AEP", "OEP"), annual)}


def curves(result, return_periods=CURVE_RETURN_PERIODS):
    """{"AEP": (RPs, 1 + LoBs), "OEP": ...}: simulated losses at the return periods (R type 4 quantiles)."""
    aep, oep = result.annual()
    probabilities = 1.0 - 1.0 / np.asarray(return_periods, dtype=float)
    return {name: np.column_stack([r_quantile_type4(sample[:, column], probabilities)
                                   for column in range(sample.shape[1])])
            for name, sample in (("AEP", aep), ("OEP", oep))}
