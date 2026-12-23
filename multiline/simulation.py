"""Simulation of the event losses of a peril, and its annual AEP / OEP.

Port of 3-random_loss_generator.R and 3-random_loss_generatorfunctions.R (function
multiline_losses):

  1. number of events of each simulated year, drawn from the frequency of the peril
     (Poisson or Negative Binomial, before the miss factors);
  2. for each event, one standard normal variate per LoB, correlated with the Cholesky
     factor of the correlation matrix (Gaussian copula); LoBs correlated at exactly 1
     share the same variate, as in R (reduce_correlation_matrix);
  3. loss of each LoB = severity quantile at Phi(variate), capped at the PML of the LoB;
  4. each event hits each LoB with probability 1 - miss factor (otherwise its loss is 0);
  5. total loss of the event = sum over the LoBs; per year, AEP sample = sum of the
     event losses, OEP sample = largest event loss (0 for a year without event).

The random numbers cannot be those of R (another generator), so the parity with R is
statistical: the simulated OEP of each LoB is compared with its exact OEP (calibration),
with a Monte Carlo confidence band (scenario backtest).

Differences with R, on purpose:
  * every peril has its own random stream (seed derived from SIMULATION_SEED and the
    entity, peril, zone and currency codes): R sets the same seed (the target year) for
    every peril, which makes perils with the same frequency law (e.g. both Poisson,
    whatever their means) dependent in the full-size simulation (BUG-007);
  * random numbers at fixed addresses (RandomStreams): each one depends only on the seed
    of the peril and on its address (year; year, rank of the event in the year, LoB name),
    the number of events of a year is drawn by inversion of the frequency cdf. A change
    of input only moves what it changes (common random numbers for the year-on-year
    analysis), and a run gives the same results with or without year-on-year analysis.
    R draws its numbers one after the other (rpois / rnbinom, rnorm, rbinom);
  * a correlation matrix that is positive semi-definite but singular (other than LoBs
    correlated at 1) is factorised through its eigenvalues; R's chol() stops the run;
  * the simulated loss at a scenario return period is the empirical quantile at that
    return period; R interpolates between the quantiles at the two nearest integer
    return periods (and gives NA beyond 1,000 years);
  * R's loop adding simulated years until a precision criterion is met is dead code
    (auto_trials is always FALSE): the number of simulated years is the one asked; a
    warning tells when it is too small for the scenarios to be checked precisely.
"""

import hashlib
import math
import time
import zlib
from dataclasses import dataclass, field

import numpy as np
from scipy import stats
from scipy.special import ndtr, ndtri

from multiline.model import SIMULATION_SEED
from multiline.oep import oep_loss, oep_return_period

TOTAL = "Total_Loss"
CHUNK_EVENTS = 250_000                      # events simulated at once (bounded memory)
CURVE_RETURN_PERIODS = np.r_[np.arange(1, 1001), 2000].astype(float)   # R RP2
CRITERION_RETURN_PERIOD = 200.0             # R RP_Criterion, checked for every LoB
CUSTOM_RETURN_PERIODS = (100.0, 200.0)      # R RP_tmp: return periods checked for a custom LoB
CONFIDENCE_Z = 1.959963984540054            # 95 % two-sided normal quantile
PRECISION_WARNING = 0.10                    # relative half-width of the 95 % band of a simulated scenario loss


# ------------------------------------------------------------------------------------ random streams

def peril_seed(parameters):
    """Seed sequence of a peril: SIMULATION_SEED and a stable key of the peril (not the target year)."""
    key = "|".join([parameters.entity_code, parameters.peril_code, parameters.zone_code, parameters.currency_code])
    return np.random.SeedSequence([SIMULATION_SEED, zlib.crc32(key.encode("utf-8"))])


# Random numbers at fixed addresses (counter-based generator). Each random number is a function of
# the seed of the peril and of its address: (stream, year), or (stream, year, rank of the event in the
# year, LoB). It does not depend on how many other numbers were drawn before it: a year keeps its
# random numbers whatever happens in the other years, an event keeps its numbers when another event is
# added to its year, a LoB keeps its numbers when another LoB is added or removed. This makes the steps
# of a year-on-year analysis use common random numbers, so that the change between two steps is the
# effect of the input that changed, not Monte Carlo noise; and a run with or without year-on-year
# analysis gives the same results.
#
# The address is mixed into 64 bits by the SplitMix64 finaliser (a bijection of the 64-bit integers with
# full avalanche, the output function of the SplitMix64 generator), field by field, and the 53 upper
# bits give a uniform number in (0, 1), never 0 or 1.

STREAM_COUNTS = 1        # number of events of a year
STREAM_SEVERITY = 2      # normal variate of an event for a LoB (copula)
STREAM_MISS = 3          # uniform of an event for a LoB, compared with 1 - miss factor
_GOLDEN = np.uint64(0x9E3779B97F4A7C15)
_MIX_1, _MIX_2 = np.uint64(0xBF58476D1CE4E5B9), np.uint64(0x94D049BB133111EB)
_SHIFTS = (np.uint64(30), np.uint64(27), np.uint64(31), np.uint64(11))


def _mix(x):
    """SplitMix64 finaliser, vectorised (wrap-around 64-bit arithmetic)."""
    with np.errstate(over="ignore"):
        x = (x ^ (x >> _SHIFTS[0])) * _MIX_1
        x = (x ^ (x >> _SHIFTS[1])) * _MIX_2
        return x ^ (x >> _SHIFTS[2])


def _absorb(state, values):
    """State after adding one field of the address (an integer array)."""
    with np.errstate(over="ignore"):
        return _mix(state + (np.asarray(values).astype(np.uint64) + np.uint64(1)) * _GOLDEN)


def _to_uniform(state):
    """Uniform numbers in (0, 1) from the 53 upper bits: (k + 0.5) / 2^53."""
    return ((state >> _SHIFTS[3]).astype(np.float64) + 0.5) * 2.0 ** -53


def lob_key(name):
    """64-bit key of a LoB name: its random numbers depend on its name, not on its position."""
    return np.uint64(int.from_bytes(hashlib.blake2b(name.encode("utf-8"), digest_size=8).digest(), "little"))


class RandomStreams:
    """Random numbers of a peril at fixed addresses."""

    def __init__(self, seed):
        sequence = seed if isinstance(seed, np.random.SeedSequence) else np.random.SeedSequence(seed)
        self.base = np.uint64(sequence.generate_state(1, np.uint64)[0])

    def year_uniforms(self, stream, years):
        """One uniform per year (years: array of year numbers)."""
        return _to_uniform(_absorb(_absorb(self.base, stream), years))

    def event_states(self, stream, years, ranks):
        """State of each event (year, rank of the event in its year, from 0)."""
        return _absorb(_absorb(_absorb(self.base, stream), years), ranks)

    @staticmethod
    def lob_uniforms(event_states, keys):
        """(events, LoBs) uniforms: one per event and LoB key."""
        keys = np.asarray(keys, dtype=np.uint64)
        return _to_uniform(_absorb(event_states[:, None], keys[None, :]))


def frequency_cdf(frequency):
    """cdf of the number of events per year at 0, 1, ..., up to where it reaches 1 - 2^-54."""
    if frequency.distribution == "Poisson":
        law = stats.poisson(frequency.mean)
    else:
        law = stats.nbinom(frequency.r, frequency.p)
    top = 16
    while law.sf(top) > 2.0 ** -55:      # beyond every uniform: (k + 0.5) / 2^53 <= 1 - 2^-54
        top *= 2
    return law.cdf(np.arange(top + 1))


def simulate_counts(frequency, uniforms):
    """Number of events of each year by inversion of the frequency cdf: N = min{k : F(k) >= u}.

    The count is an increasing function of the uniform: a higher frequency never removes an event from
    a year, it can only add some (common random numbers between frequencies).
    """
    if frequency.mean <= 0:
        return np.zeros(len(uniforms), dtype=np.int64)
    return np.searchsorted(frequency_cdf(frequency), uniforms, side="left").astype(np.int64)


# ------------------------------------------------------------------------------------ copula

@dataclass(frozen=True)
class CopulaFactor:
    factor: np.ndarray        # lower triangular (or eigen) factor of the reduced matrix
    columns: np.ndarray       # for each LoB, the column of the reduced matrix it uses
    method: str               # "Cholesky" or "eigenvalues"


def copula_factor(correlation):
    """Factor of the correlation matrix used to correlate the normal variates.

    As R (reduce_correlation_matrix), LoBs correlated at exactly 1 share one variate and
    the matrix of the remaining LoBs is factorised by Cholesky. A positive semi-definite
    matrix that is still singular is factorised through its eigenvalues (R stops), the
    rows being rescaled so that every variate keeps a unit variance.
    """
    values = np.asarray(correlation, dtype=float)
    values = (values + values.T) / 2.0
    size = len(values)
    root = list(range(size))

    def find(index):
        while root[index] != index:
            index = root[index]
        return index

    for j in range(size):
        for i in range(j):
            if values[i, j] == 1.0:
                root[find(j)] = find(i)
    roots = sorted({find(index) for index in range(size)})
    columns = np.array([roots.index(find(index)) for index in range(size)])
    reduced = values[np.ix_(roots, roots)]
    try:
        return CopulaFactor(np.linalg.cholesky(reduced), columns, "Cholesky")
    except np.linalg.LinAlgError:
        eigenvalues, vectors = np.linalg.eigh(reduced)
        factor = vectors * np.sqrt(np.clip(eigenvalues, 0.0, None))
        factor /= np.linalg.norm(factor, axis=1, keepdims=True)
        return CopulaFactor(factor, columns, "eigenvalues")


# ------------------------------------------------------------------------------------ simulation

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


# ------------------------------------------------------------------------------------ empirical quantiles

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


def curves(result, return_periods=CURVE_RETURN_PERIODS):
    """{"AEP": (RPs, 1 + LoBs), "OEP": ...}: simulated losses at the return periods (R type 4 quantiles)."""
    aep, oep = result.annual()
    probabilities = 1.0 - 1.0 / np.asarray(return_periods, dtype=float)
    return {name: np.column_stack([r_quantile_type4(sample[:, column], probabilities)
                                   for column in range(sample.shape[1])])
            for name, sample in (("AEP", aep), ("OEP", oep))}


# ------------------------------------------------------------------------------------ scenario backtest

@dataclass(frozen=True)
class BacktestRow:
    lob: str
    kind: str                     # "RP1", "RP2", "criterion" (scenario LoBs) or "custom"
    return_period: float
    target_loss: float            # scenario loss (RP1 / RP2) or exact OEP loss of the calibrated law
    exact_loss: float             # exact OEP loss of the calibrated law, capped at the PML
    simulated_loss: float         # empirical OEP quantile of the simulation
    simulated_return_period: float  # years / years whose largest loss reaches exact_loss
    z_score: float                # (years reaching exact_loss - expected) / binomial standard deviation
    band_low: float               # 95 % Monte Carlo band of the simulated loss
    band_high: float

    @property
    def gap(self):
        return self.simulated_loss / self.target_loss - 1.0

    @property
    def precision(self):
        """Relative half-width of the 95 % band of the simulated loss."""
        return (self.band_high - self.band_low) / (2.0 * self.exact_loss)


def backtest_return_periods(lob_inputs):
    if lob_inputs.is_custom:
        return [("custom", rp, None) for rp in CUSTOM_RETURN_PERIODS]
    scenario = lob_inputs.scenario
    rows = [("RP1", scenario.return_period_1, scenario.loss_1), ("RP2", scenario.return_period_2, scenario.loss_2)]
    if CRITERION_RETURN_PERIOD not in (scenario.return_period_1, scenario.return_period_2):
        rows.append(("criterion", CRITERION_RETURN_PERIOD, None))
    return rows


def scenario_backtest(peril, calibration, result):
    """Simulated vs exact OEP loss of each LoB at its scenario return periods (and RP 200)."""
    _, oep = result.annual()
    rows = []
    for column, name in enumerate(result.lob_names, start=1):
        lob_inputs, lob = peril.lobs[name], calibration.lobs[name]
        sample = oep[:, column]
        for kind, rp, scenario_loss in backtest_return_periods(lob_inputs):
            exact = float(oep_loss(lob.frequency, lob.severity, rp, lob_inputs.pml))
            probability = 1.0 / rp
            reached = int(np.count_nonzero(sample >= exact))
            # exact probability of reaching exact_loss: 1 / RP, more at the PML (losses capped at the PML)
            level_probability = 1.0 / float(oep_return_period(lob.frequency, lob.severity, exact))
            z_score = (reached - result.years * level_probability) / math.sqrt(
                result.years * level_probability * (1.0 - level_probability))
            half_width = CONFIDENCE_Z * math.sqrt(probability * (1.0 - probability) / result.years)
            low_rp = 1.0 / (probability + half_width)
            high_rp = 1.0 / (probability - half_width) if probability > half_width else math.inf
            band = oep_loss(lob.frequency, lob.severity, [low_rp, high_rp], lob_inputs.pml)
            band_low = float(band[0]) if np.isfinite(band[0]) else 0.0
            rows.append(BacktestRow(
                name, kind, rp, scenario_loss if scenario_loss is not None else exact, exact,
                float(r_quantile_type4(sample, [1.0 - probability])[0]),
                result.years / reached if reached else math.inf, z_score, band_low,
                float(band[1]) if np.isfinite(band[1]) else lob_inputs.pml))
    return rows


def check_backtest(rows, years, log):
    """Warning SIM-PRECISION when the simulation is too short to check a scenario precisely."""
    by_lob = {}
    for row in rows:
        if row.kind in ("RP1", "RP2") and row.precision > PRECISION_WARNING:
            by_lob.setdefault(row.lob, []).append(row)
    for lob, lob_rows in by_lob.items():
        details = "; ".join(f"RP {row.return_period:g}: {row.simulated_loss:,.0f} (95 % band "
                            f"{row.band_low:,.0f} to {row.band_high:,.0f}, +/-{row.precision:.0%})" for row in lob_rows)
        log.warning("SIM-PRECISION",
                    f"with {years:,} simulated years the simulated scenario losses are imprecise: {details}",
                    location=lob,
                    hint="increase the number of simulated years in parameters.xlsx (the band shrinks as "
                         "1 / sqrt(years))")


def describe_backtest(row):
    target = "scenario" if row.kind in ("RP1", "RP2") else "exact"
    return (f"RP {row.return_period:g}: simulated {row.simulated_loss:,.0f} vs {target} {row.target_loss:,.0f} "
            f"({row.gap:+.1%}; 95 % band {row.band_low:,.0f} to {row.band_high:,.0f})")
