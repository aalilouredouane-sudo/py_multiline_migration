"""Simulation of the event losses of a peril, AEP / OEP and scenario backtest (phase 4).

The random numbers of Python cannot be those of R: the simulation is checked
statistically, against the exact model (frequency, copula, severities, OEP of the
calibration) and against the full-size R simulations of the test runs. Every statistical
check uses a fixed seed and a bound of at least 4.5 standard deviations, so that a
correct simulation fails a check with a probability below 1e-5.
"""

import csv
import math
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from multiline.common.issues import IssueLog
from multiline.frequency.laws import FrequencyModel, NEGATIVE_BINOMIAL, POISSON
from multiline.inputs.reading import load_peril
from multiline.run.orchestration import run
from multiline.severity.fitting import calibrate_peril
from multiline.simulation.backtest import check_backtest, scenario_backtest
from multiline.simulation.copula import copula_factor
from multiline.simulation.losses import (CURVE_RETURN_PERIODS, SimulationResult, TOTAL, curves, r_quantile_type4,
                                         simulate_peril)
from multiline.simulation.random_streams import (RandomStreams, STREAM_COUNTS, STREAM_MISS, STREAM_SEVERITY, lob_key,
                                                 peril_seed, simulate_counts)
from converted_inputs import converted_test_cases
from tests.builders import BASE_CUSTOM, modified_lobs, write_peril, write_run_settings
from tests.evidence import TraceableTestCase

DATA_DIR = Path(__file__).resolve().parent / "data"
R_REFERENCE = DATA_DIR / "r_reference"
R_SIMULATION = R_REFERENCE / "simulation"
TEST_INPUTS = converted_test_cases()
Z_BOUND = 4.5
R_YEARS = 1_000_000          # simulation size of the R test runs
CHECK_RETURN_PERIODS = (5, 10, 20, 25, 50, 100, 200, 250, 500, 1000)


def single(peril):
    return peril[0] if isinstance(peril, tuple) else peril


def calibrated(folder):
    peril = single(load_peril(Path(folder)))
    return peril, calibrate_peril(peril, IssueLog())


def synthetic(tmp, **options):
    return calibrated(write_peril(Path(tmp) / "inputs" / "peril", **options))


def binomial_z(count, trials, probability):
    return (count - trials * probability) / math.sqrt(trials * probability * (1.0 - probability))


def r_test_run_perils():
    """(case, peril name) of every R test run with a full-size OEP curve."""
    return [(path.parts[-3], path.parts[-2]) for path in sorted(R_REFERENCE.glob("*/*/aep_oep.csv"))]


class TestFrequencyAndCopula(TraceableTestCase):
    def test_number_of_events_per_year(self):
        """[SIM-001] The simulated numbers of events per year follow the peril frequency

        Purpose: the number of events of each simulated year is drawn from the peril
            frequency (Poisson, or Negative Binomial with R's size / prob parameters), by
            inversion of its cdf from one uniform per year (random numbers at fixed addresses).
        Source: 3-random_loss_generatorfunctions.R (multiline_losses: get.random.number
            -> rpois / rnbinom); frozen event years of the R test runs
            (tests/data/r_reference/simulation/event_years.csv, validation/parity/extract_r_event_years.py).
        Expected: for 4 frequencies (Poisson 0.1 and 3, Negative Binomial 0.08 / 0.12 and
            1 / 4) and 1,000,000 years, the share of years with 0, 1, 2 and 3 or more
            events and the mean number of events within 4.5 standard deviations of the
            exact model; the R test runs pass the same check on their mean.
        """
        years = 1_000_000
        for seed, frequency in enumerate((FrequencyModel(POISSON, 0.1, 0.1), FrequencyModel(POISSON, 3.0, 3.0),
                                          FrequencyModel(NEGATIVE_BINOMIAL, 0.08, 0.12),
                                          FrequencyModel(NEGATIVE_BINOMIAL, 1.0, 4.0))):
            uniforms = RandomStreams(seed).year_uniforms(STREAM_COUNTS, np.arange(1, years + 1))
            counts = simulate_counts(frequency, uniforms)
            law = stats.poisson(frequency.mean) if frequency.distribution == POISSON else \
                stats.nbinom(frequency.r, frequency.p)
            name = f"{frequency.distribution} {frequency.mean:g} / {frequency.variance:g}"
            for label, observed, probability in (("0 events", counts == 0, law.pmf(0)),
                                                 ("1 event", counts == 1, law.pmf(1)),
                                                 ("2 events", counts == 2, law.pmf(2)),
                                                 ("3 or more events", counts >= 3, law.sf(2))):
                z_score = binomial_z(int(observed.sum()), years, probability)
                self.check_true(f"{name}: share of years with {label} (z-score)", abs(z_score) <= Z_BOUND,
                                f"z = {z_score:.2f}")
            z_score = (counts.mean() - frequency.mean) / math.sqrt(frequency.variance / years)
            self.check_true(f"{name}: mean number of events (z-score)", abs(z_score) <= Z_BOUND, f"z = {z_score:.2f}")

        reference = pd.read_csv(R_SIMULATION / "event_years.csv")
        for row in reference[reference["other_peril"].isna()].itertuples():
            frequency = pd.read_csv(R_REFERENCE / row.case / row.peril / "frequency.csv")
            mean, variance = float(frequency["input_mean"][0]), float(frequency["input_variance"][0])
            variance = max(variance, mean)
            z_score = (row.mean_events - mean) / math.sqrt(variance / row.years)
            self.check_true(f"R {row.case}/{row.peril}: mean number of events (z-score)", abs(z_score) <= Z_BOUND,
                            f"z = {z_score:.2f}")

    def test_copula_factor(self):
        """[SIM-002] The normal variates of the LoBs have the input correlations

        Purpose: the Gaussian copula correlates one standard normal variate per LoB with
            a factor of the correlation matrix. As R, LoBs correlated at exactly 1 share
            one variate; a singular positive semi-definite matrix (accepted by the input
            checks) is factorised through its eigenvalues, where R's chol() stops.
        Source: 3-random_loss_generatorfunctions.R (reduce_correlation_matrix,
            get_correlated_sample, chol).
        Expected: factor x factor' equal to the matrix within 1e-12 (Cholesky for a
            regular matrix, eigenvalues for a singular one, unit variances); a chain of
            LoBs at 1 shares one column; simulated correlations of the normal variates
            within 4.5 standard errors of the input ((1 - rho^2) / sqrt(events)); two LoBs
            at 1 hit by the same event (below their PML) are at the same probability level
            of their law.
        """
        regular = np.full((4, 4), 0.75) + 0.25 * np.eye(4)
        factor = copula_factor(regular)
        self.check_equal("regular matrix: method", factor.method, "Cholesky")
        self.check_close("regular matrix: |factor x factor' - matrix|",
                         np.abs(factor.factor @ factor.factor.T - regular).max(), 0.0, abs_tol=1e-12)
        chain = np.array([[1, 1, 1, .3], [1, 1, 1, .3], [1, 1, 1, .3], [.3, .3, .3, 1]], dtype=float)
        self.check_equal("LoBs at 1 (A~B, B~C): columns", copula_factor(chain).columns.tolist(), [0, 0, 0, 1])
        singular = np.array([[1, .5, .5], [.5, 1, -.5], [.5, -.5, 1]])
        factor = copula_factor(singular)
        self.check_equal("singular matrix: method", factor.method, "eigenvalues")
        self.check_close("singular matrix: |factor x factor' - matrix|",
                         np.abs(factor.factor @ factor.factor.T - singular).max(), 0.0, abs_tol=1e-12)

        names = ["Hull", "Liability", "Property"]
        for label, matrix in (("0.75", {a: {b: 1.0 if a == b else 0.75 for b in names} for a in names}),
                              ("singular", {a: {b: singular[i, j] for j, b in enumerate(names)}
                                            for i, a in enumerate(names)}),
                              ("Hull~Liability at 1", {"Hull": {"Hull": 1, "Liability": 1, "Property": .4},
                                                       "Liability": {"Hull": 1, "Liability": 1, "Property": .4},
                                                       "Property": {"Hull": .4, "Liability": .4, "Property": 1}})):
            with tempfile.TemporaryDirectory() as tmp:
                peril, calibration = synthetic(tmp, correlation=matrix)
            result = simulate_peril(peril, calibration, 1_000_000)
            expected = peril.correlation.loc[names, names].to_numpy()
            standard_error = (1 - expected ** 2) / math.sqrt(result.events)
            excess = np.abs(result.normal_correlation - expected) - Z_BOUND * np.maximum(standard_error, 1e-12)
            self.check_true(f"{label}: simulated correlations within 4.5 standard errors", excess.max() <= 0,
                            np.round(result.normal_correlation, 4).tolist())
            if label.endswith("at 1"):
                hull, liability = (calibration.lobs[name].severity for name in ("Hull", "Liability"))
                pml = [peril.lobs[name].pml for name in ("Hull", "Liability")]
                both = (result.losses[:, 0] > 0) & (result.losses[:, 1] > 0) & (result.losses[:, 0] < pml[0]) \
                    & (result.losses[:, 1] < pml[1])
                gap = np.abs(hull.cdf(result.losses[both, 0]) - liability.cdf(result.losses[both, 1]))
                self.check_close("LoBs at 1: same probability level", gap.max(), 0.0, abs_tol=1e-9)

    def test_miss_factors_and_pml(self):
        """[SIM-003] Each event hits each LoB with probability 1 - miss factor; losses capped at the PML

        Purpose: R multiplies each event loss of a LoB by an independent Bernoulli(1 - miss
            factor) and caps the severity at the PML of the LoB.
        Source: 3-random_loss_generatorfunctions.R (rbinom(1 - missfactor),
            get_multiline_losses: pmin(quantile, PML)).
        Expected: share of events hitting each LoB (miss factors 0, 0.25, 0.5) and share of
            events hitting two LoBs within 4.5 standard deviations of 1 - miss factor and
            of the product; a missed LoB loses 0, a hit LoB between its threshold and PML;
            number of losses equal to the PML within 4.5 standard deviations of
            hits x P(severity >= PML).
        """
        with tempfile.TemporaryDirectory() as tmp:
            peril, calibration = synthetic(tmp, lobs=modified_lobs(Hull={"pml": 4e7}))
        result = simulate_peril(peril, calibration, 1_000_000)
        hits = result.losses > 0
        for index, name in enumerate(result.lob_names):
            lob = peril.lobs[name]
            z_score = binomial_z(int(hits[:, index].sum()), result.events, 1 - lob.miss_factor) \
                if lob.miss_factor else 0.0
            self.check_true(f"{name}: share of events hit (miss factor {lob.miss_factor:g})",
                            abs(z_score) <= Z_BOUND and (lob.miss_factor or hits[:, index].all()), f"z = {z_score:.2f}")
            hit_losses = result.losses[hits[:, index], index]
            self.check_true(f"{name}: hit losses between threshold and PML",
                            hit_losses.min() >= lob.threshold and hit_losses.max() <= lob.pml,
                            f"{hit_losses.min():,.0f} to {hit_losses.max():,.0f}")
        both = hits[:, 1] & hits[:, 2]
        probability = (1 - peril.lobs["Liability"].miss_factor) * (1 - peril.lobs["Property"].miss_factor)
        z_score = binomial_z(int(both.sum()), result.events, probability)
        self.check_true("Liability and Property hit together (independent misses)", abs(z_score) <= Z_BOUND,
                        f"z = {z_score:.2f}")
        hull = calibration.lobs["Hull"].severity
        capped = int((result.losses[:, 0] == 4e7).sum())
        z_score = binomial_z(capped, int(hits[:, 0].sum()), float(1 - hull.cdf(4e7)))
        self.check_true("Hull: losses capped at the PML", capped > 0 and abs(z_score) <= Z_BOUND,
                        f"{capped} capped losses, z = {z_score:.2f}")

    def test_severity_of_the_simulated_losses(self):
        """[SIM-004] The simulated losses of each LoB follow its calibrated severity

        Purpose: loss = severity quantile at Phi(normal variate), for the four fitted
            laws and a custom table.
        Source: 3-random_loss_generatorfunctions.R (get_multiline_losses), 0-DistributionS4.R
            (get.quantile).
        Expected: for each LoB (Lognormal, GPD, Weibull, custom; Pareto RT in SIM-007),
            the probability levels F(loss) of the hit losses below the PML are uniform:
            Kolmogorov-Smirnov p-value above 1e-5.
        """
        with tempfile.TemporaryDirectory() as tmp:
            peril, calibration = synthetic(tmp, custom=BASE_CUSTOM)
        result = simulate_peril(peril, calibration, 1_000_000)
        for index, name in enumerate(result.lob_names):
            severity, pml = calibration.lobs[name].severity, peril.lobs[name].pml
            losses = result.losses[:, index]
            losses = losses[(losses > 0) & (losses < pml)]
            levels = severity.cdf(losses) / severity.cdf(pml)
            p_value = stats.kstest(levels, "uniform").pvalue
            self.check_true(f"{name} ({type(severity).__name__}): Kolmogorov-Smirnov p-value", p_value > 1e-5,
                            f"p = {p_value:.3g} on {len(losses):,} losses")


class TestCurves(TraceableTestCase):
    def test_port_of_r_quantile_type_4(self):
        """[SIM-005] The empirical quantiles are a bit-for-bit port of R's quantile(type = 4)

        Purpose: R reads every simulated AEP / OEP at a return period with
            quantile(x, 1 - 1 / RP, type = 4); the Python port must give the same doubles.
        Source: 3-random_loss_generator.R (res_CF2); frozen R results
            tests/data/r_reference/simulation/quantiles.csv (validation/parity/dump_r_quantiles.R):
            8 samples (zeros, ties, a single value, lognormal, OEP-like) x 18 probabilities
            (0, 1, 1 - 1 / RP).
        Expected: the 144 quantiles identical to R's (same doubles).
        """
        samples = pd.read_csv(R_SIMULATION / "samples.csv", dtype=str)
        quantiles = pd.read_csv(R_SIMULATION / "quantiles.csv", dtype=str)
        identical = 0
        for name, group in quantiles.groupby("sample"):
            values = np.array([float.fromhex(v) for v in samples.loc[samples["sample"] == name, "value"]])
            probabilities = np.array([float.fromhex(v) for v in group["probability"]])
            expected = [float.fromhex(v) for v in group["quantile"]]
            actual = r_quantile_type4(values, probabilities)
            self.check_equal(f"{name} ({len(values)} values): quantiles (hex)", [v.hex() for v in actual],
                             [v.hex() for v in expected])
            identical += len(expected)
        self.check_equal("quantiles compared", identical, 144)

    def test_annual_aep_and_oep(self):
        """[SIM-006] AEP and OEP samples: sum and largest event loss of each year

        Purpose: per simulated year, AEP = sum of the event losses, OEP = largest event
            loss (for the total: largest event total, not the sum of the LoB maxima);
            a year without event counts with a loss of 0.
        Source: 3-random_loss_generatorfunctions.R (get_AEP_OEP: sum / max by year,
            missing years added with 0).
        Expected: on a hand-made set of 6 events over 6 years, the exact annual values;
            curves read at RP 1 to 1,000 and 2,000 with R's quantile type 4.
        """
        losses = np.array([[1, 5], [3, 0], [0, 0], [2, 2], [0, 7], [4, 1]], dtype=float)
        result = SimulationResult(["A", "B"], 6, np.array([1, 1, 3, 4, 4, 4]), losses, np.eye(2), "Cholesky", 0.0)
        aep, oep = result.annual()
        self.check_equal("columns", result.curve_names, [TOTAL, "A", "B"])
        self.check_equal("AEP total by year", aep[:, 0].tolist(), [9, 0, 0, 16, 0, 0])
        self.check_equal("OEP total by year (largest event total)", oep[:, 0].tolist(), [6, 0, 0, 7, 0, 0])
        self.check_equal("AEP A by year", aep[:, 1].tolist(), [4, 0, 0, 6, 0, 0])
        self.check_equal("OEP A by year", oep[:, 1].tolist(), [3, 0, 0, 4, 0, 0])
        self.check_equal("OEP B by year", oep[:, 2].tolist(), [5, 0, 0, 7, 0, 0])
        tables = curves(result)
        self.check_equal("curve return periods", (CURVE_RETURN_PERIODS[0], CURVE_RETURN_PERIODS[-2],
                                                  CURVE_RETURN_PERIODS[-1], len(CURVE_RETURN_PERIODS)),
                         (1.0, 1000.0, 2000.0, 1001))
        expected = r_quantile_type4(oep[:, 0], 1 - 1 / CURVE_RETURN_PERIODS)
        self.check_equal("OEP total curve = type 4 quantiles", tables["OEP"][:, 0].tolist(), expected.tolist())


class TestBacktest(TraceableTestCase):
    def test_simulated_oep_matches_the_exact_oep(self):
        """[SIM-007] The simulated OEP of every LoB agrees with its exact OEP

        Purpose: end-to-end check of the simulation of a LoB (frequency, miss factor,
            copula, severity, PML): the number of simulated years whose largest loss
            reaches the exact OEP loss at a return period RP is binomial(years, 1 / RP).
        Source: R scenario backtest (3-random_loss_generator.R, Scenarios_RP); exact OEP
            of the calibrated laws (multiline.severity.oep).
        Expected: on the 3 test perils (5 LoBs with the four fitted laws and Poisson
            frequency; Negative Binomial; 2 LoBs) x 40 seeds x 100,000 years, the
            z-scores of the scenario return periods have a mean within +/-0.3 and a
            standard deviation between 0.75 and 1.3, and the simulated scenario losses
            fall in their 95 % band in 88 % to 99.5 % of the cases.
        """
        for case in ("multi_lob/Construction", "multi_peril/Marine", "mixed/Health-PA-WC"):
            peril, calibration = calibrated(TEST_INPUTS / case)
            z_scores, inside = [], []
            for seed in range(40):
                result = simulate_peril(peril, calibration, 100_000, seed=seed)
                for row in scenario_backtest(peril, calibration, result):
                    z_scores.append(row.z_score)
                    inside.append(row.band_low <= row.simulated_loss <= row.band_high)
            z_scores = np.array(z_scores)
            self.check_true(f"{case}: mean z-score", abs(z_scores.mean()) <= 0.3, f"{z_scores.mean():.3f}")
            self.check_true(f"{case}: standard deviation of the z-scores", 0.75 <= z_scores.std() <= 1.3,
                            f"{z_scores.std():.3f} ({len(z_scores)} z-scores)")
            self.check_true(f"{case}: share of simulated losses inside their 95 % band",
                            0.88 <= np.mean(inside) <= 0.995, f"{np.mean(inside):.3f}")

    def test_precision_warning(self):
        """[SIM-008] The user is warned when the simulation is too short to check the scenarios

        Purpose: R had a loop adding simulated years until the loss at RP 200 was within
            1 % (dead code: auto_trials always FALSE). Python simulates the number of years
            asked and warns when the 95 % band of a simulated scenario loss is wider than
            +/-10 %, so that the user can increase the number of simulated years.
        Source: 3-random_loss_generator.R (auto_trials, criterion, SMART_trials_incr_plus_1);
            migration decision.
        Expected: warning SIM-PRECISION with the band and the hint for the LoBs of the
            Construction test peril with 10,000 years; none with 1,000,000 years.
        """
        peril, calibration = calibrated(TEST_INPUTS / "multi_lob" / "Construction")
        for years, expected in ((10_000, True), (1_000_000, False)):
            result = simulate_peril(peril, calibration, years, seed=1)
            log = IssueLog()
            check_backtest(scenario_backtest(peril, calibration, result), years, log)
            warnings_ = [issue for issue in log.warnings if issue.code == "SIM-PRECISION"]
            self.check_equal(f"{years:,} years: SIM-PRECISION raised", bool(warnings_), expected)
            if warnings_:
                self.check_true("message gives the band and the hint",
                                "95 % band" in warnings_[0].message and "simulated years" in warnings_[0].hint,
                                warnings_[0].describe())

    def test_reproducible_and_independent_perils(self):
        """[SIM-009] A peril always gives the same simulation, whatever the other perils and the year

        Purpose: identical inputs must give identical results (fixed seed, decision of
            2026-12-20); each peril has its own random stream derived from the seed and
            its entity, peril, zone and currency codes, so that a peril does not depend on
            the other perils of the run nor on the target year.
        Source: migration decisions (fixed seed, independent of the target year).
        Expected: two simulations of a peril identical; same seed for another target year;
            different seeds for another peril code or zone.
        """
        peril, calibration = calibrated(TEST_INPUTS / "multi_peril" / "Aviation")
        first = simulate_peril(peril, calibration, 200_000)
        second = simulate_peril(peril, calibration, 200_000)
        self.check_true("same event years and losses", np.array_equal(first.event_years, second.event_years)
                        and np.array_equal(first.losses, second.losses), f"{first.events} events")
        parameters = peril.parameters
        base = peril_seed(parameters).entropy
        from dataclasses import replace
        self.check_equal("seed for another target year", peril_seed(replace(parameters, target_year=2030)).entropy,
                         base)
        self.check_true("seed for another peril", peril_seed(replace(parameters, peril_code="XX")).entropy != base)
        self.check_true("seed for another zone", peril_seed(replace(parameters, zone_code="DEU")).entropy != base)

    def test_common_random_numbers(self):
        """[SIM-011] Random numbers at fixed addresses: a change of input only moves what it changes

        Purpose: the year-on-year analysis compares simulations that differ by one input; with
            common random numbers the change between two steps is the effect of that input, not
            Monte Carlo noise, and a run with or without year-on-year analysis gives the same
            results. Each random number depends only on the seed of the peril and on its address
            (year; year, rank of the event in the year and LoB name).
        Source: year-on-year design (decision of 2026-12-22: a run without YoY gives the same N
            as a run with YoY); multi_lob/Construction (5 LoBs).
        Expected: (1) the result does not depend on the chunk size; (2) the first 20,000 years of
            a 40,000-year run are those of a 20,000-year run; (3) a 10 % higher frequency only adds
            events (never fewer events in a year) and the events kept have the same losses;
            (4) a higher miss factor of one LoB only removes losses of that LoB (its other losses
            unchanged), the other LoBs identical; (5) another severity of one LoB changes only that
            LoB; (6) a new LoB placed last (by name) leaves the other LoBs identical.
        """
        from dataclasses import replace
        peril, calibration = calibrated(TEST_INPUTS / "multi_lob" / "Construction")
        names = peril.lob_names
        years = 40_000
        base = simulate_peril(peril, calibration, years)
        chunked = simulate_peril(peril, calibration, years, chunk_events=997)
        self.check_true("(1) same result with chunks of 997 events",
                        np.array_equal(base.event_years, chunked.event_years) and np.array_equal(base.losses,
                                                                                                 chunked.losses),
                        f"{base.events:,} events")
        half = simulate_peril(peril, calibration, years // 2)
        kept = base.event_years <= years // 2
        self.check_true("(2) first 20,000 years identical in a 40,000-year run",
                        np.array_equal(base.event_years[kept], half.event_years)
                        and np.array_equal(base.losses[kept], half.losses), f"{half.events:,} events")

        frequency = calibration.frequency
        higher = replace(calibration, frequency=FrequencyModel(frequency.distribution, frequency.mean * 1.1,
                                                               frequency.variance * 1.1))
        more = simulate_peril(peril, higher, years)
        counts = np.bincount(base.event_years, minlength=years + 1)
        more_counts = np.bincount(more.event_years, minlength=years + 1)
        self.check_true("(3) never fewer events in a year", bool((more_counts >= counts).all()),
                        f"{base.events:,} -> {more.events:,} events, {int((more_counts != counts).sum()):,} years "
                        "changed")
        rank = np.arange(more.events) - np.repeat(np.cumsum(more_counts) - more_counts, more_counts)
        same_events = rank < counts[more.event_years]
        self.check_true("(3) events kept have the same losses", np.array_equal(more.losses[same_events], base.losses),
                        f"{int(same_events.sum()):,} events compared")

        target = names[0]
        lobs = dict(peril.lobs)
        lobs[target] = replace(lobs[target], miss_factor=min(1.0, lobs[target].miss_factor + 0.3))
        missed = simulate_peril(replace(peril, lobs=lobs), calibration, years)
        column = names.index(target)
        others = [i for i in range(len(names)) if i != column]
        removed = (base.losses[:, column] > 0) & (missed.losses[:, column] == 0)
        self.check_true("(4) miss factor: only losses of that LoB removed, the rest unchanged",
                        np.array_equal(missed.losses[:, others], base.losses[:, others])
                        and bool((missed.losses[:, column][~removed] == base.losses[:, column][~removed]).all())
                        and not bool(((base.losses[:, column] == 0) & (missed.losses[:, column] > 0)).any()),
                        f"{int(removed.sum()):,} losses of {target} removed")

        severities = dict(calibration.lobs)
        severities[target] = calibration.lobs[names[1]]
        other_law = simulate_peril(peril, replace(calibration, lobs=severities), years)
        self.check_true("(5) severity of one LoB: the other LoBs identical",
                        np.array_equal(other_law.losses[:, others], base.losses[:, others])
                        and not np.array_equal(other_law.losses[:, column], base.losses[:, column]),
                        f"{target} simulated with the law of {names[1]}")

        new_name = "ZZZ_New_LoB"
        lobs = dict(peril.lobs)
        lobs[new_name] = replace(peril.lobs[names[0]], name=new_name)
        correlation = peril.correlation.copy()
        correlation.loc[new_name] = 0.3
        correlation[new_name] = 0.3
        correlation.loc[new_name, new_name] = 1.0
        severities = dict(calibration.lobs)
        severities[new_name] = calibration.lobs[names[0]]
        added = simulate_peril(replace(peril, lobs=lobs, correlation=correlation),
                               replace(calibration, lobs=severities), years)
        self.check_true("(6) new LoB last: the other LoBs identical",
                        added.lob_names[:-1] == names and np.array_equal(added.losses[:, :-1], base.losses),
                        f"{len(names)} LoBs + {new_name}")

    def test_random_number_quality(self):
        """[SIM-012] The random numbers at fixed addresses are uniform and independent

        Purpose: the counter-based random numbers (SplitMix64 finaliser of the address) replace
            numpy's generator: they must be uniform in (0, 1) and independent between years,
            ranks, LoBs and streams.
        Source: multiline/simulation/random_streams.py (RandomStreams); statistical tests at 1,000,000 values.
        Expected: every value in (0, 1); Kolmogorov-Smirnov p-value above 0.001 for the year,
            severity and miss streams; mean and variance within 4.5 standard errors of 1/2 and
            1/12; correlation between consecutive years, ranks 0 and 1 of a year, two LoBs, the
            severity and miss streams, and the year and severity streams within 4.5 / sqrt(n);
            different LoB names give different keys; different seeds give different numbers.
        """
        size = 1_000_000
        streams = RandomStreams(20240101)
        years = np.arange(1, size + 1)
        zero = np.zeros(size, dtype=np.int64)
        keys = [lob_key("Hull"), lob_key("Cargo")]
        year_u = streams.year_uniforms(STREAM_COUNTS, years)
        severity = streams.lob_uniforms(streams.event_states(STREAM_SEVERITY, years, zero), keys)
        miss = streams.lob_uniforms(streams.event_states(STREAM_MISS, years, zero), keys)
        rank_1 = streams.lob_uniforms(streams.event_states(STREAM_SEVERITY, years, zero + 1), keys)
        for label, values in (("year stream", year_u), ("severity stream", severity[:, 0]),
                              ("miss stream", miss[:, 1])):
            self.check_true(f"{label}: in (0, 1)", bool(((values > 0) & (values < 1)).all()),
                            f"min {values.min():.2e}, max 1 - {1 - values.max():.2e}")
            p_value = stats.kstest(values, "uniform").pvalue
            self.check_true(f"{label}: Kolmogorov-Smirnov", p_value > 0.001, f"p = {p_value:.3f}")
            z_mean = (values.mean() - 0.5) / math.sqrt(1 / 12 / size)
            z_var = (values.var() - 1 / 12) / math.sqrt(1 / 180 / size)
            self.check_true(f"{label}: mean and variance", abs(z_mean) <= Z_BOUND and abs(z_var) <= Z_BOUND,
                            f"z = {z_mean:.2f}, {z_var:.2f}")
        bound = Z_BOUND / math.sqrt(size)
        for label, first, second in (("consecutive years", year_u[:-1], year_u[1:]),
                                     ("ranks 0 and 1", severity[:, 0], rank_1[:, 0]),
                                     ("two LoBs", severity[:, 0], severity[:, 1]),
                                     ("severity and miss streams", severity[:, 0], miss[:, 0]),
                                     ("year and severity streams", year_u, severity[:, 0])):
            correlation = np.corrcoef(first, second)[0, 1]
            self.check_true(f"no correlation: {label}", abs(correlation) <= bound,
                            f"{correlation:.5f} (bound {bound:.5f})")
        self.check_true("different keys for different LoB names", lob_key("Hull") != lob_key("Hull ")
                        and lob_key("Hull") != lob_key("Cargo"))
        self.check_true("different numbers for another seed",
                        not np.array_equal(RandomStreams(1).year_uniforms(STREAM_COUNTS, years[:10]), year_u[:10]))

    def test_parallel_perils(self):
        """[SIM-013] Perils simulated in parallel give the same outputs and run.log as one at a time

        Purpose: the perils are simulated several at once in worker processes (decision of
            2026-12-22, optimisation); the results must not depend on it, run.log must keep the
            order of the perils, and the number of processes must stay within the processors and
            the memory of the computer. The worker processes are started with "spawn", the only
            method on Windows (each process starts a fresh Python).
        Source: multiline/run/parallel.py (simulate_perils, worker_count).
        Expected: 3 perils, run with 3 workers and with 1: every CSV output identical byte for
            byte, run.log identical once the time stamps and the line on the number of workers are
            removed, exit code 0 both times; worker_count: 1 for one peril or one processor, at most
            processors - 1 and the number of perils, at least 1 when memory is short.
        """
        import re
        from multiline.run.parallel import peril_memory, worker_count
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            for name, zone in (("first", "France"), ("second", "Germany"), ("third", "Spain")):
                write_peril(inputs / name, parameters={"zone": zone})
            write_run_settings(inputs, {"simulated_years": 20_000, "catfile_years": 1_000, "plots": "No"})
            outputs = {}
            for workers in (3, 1):
                output = Path(tmp) / f"out_{workers}"
                with self.assertLogs("multiline", level="INFO"):
                    self.check_equal(f"exit code with {workers} worker(s)", run(inputs, output_dir=output,
                                                                               workers=workers), 0)
                outputs[workers] = output
            csv_files = sorted(p.relative_to(outputs[1]) for p in outputs[1].rglob("*.csv")
                               if "inputs_snapshot" not in p.parts)
            different = [str(p) for p in csv_files if (outputs[1] / p).read_bytes() != (outputs[3] / p).read_bytes()]
            self.check_true("same CSV outputs", bool(csv_files) and not different,
                            f"{len(csv_files)} files, different: {different}")

            def log_lines(output):
                lines = (output / "run.log").read_text(encoding="utf-8").splitlines()
                lines = [re.sub(r"^\S+ \S+ ", "", line) for line in lines if "at a time" not in line]
                return [line.replace(str(output), "<output>") for line in lines]
            self.check_true("same run.log", log_lines(outputs[1]) == log_lines(outputs[3]),
                            f"{len(log_lines(outputs[1]))} lines")

        peril, _ = calibrated(TEST_INPUTS / "multi_lob" / "Construction")
        from multiline.common.model import RunSettings
        settings = RunSettings(simulated_years=1_000_000, catfile_years=50_000)
        perils = {f"p{i}": (peril, None) for i in range(6)}
        need = peril_memory(peril, settings)
        names = list(perils)
        self.check_equal("one peril", worker_count(names[:1], perils, settings, memory=10 ** 12, cpus=8), 1)
        self.check_equal("one processor", worker_count(names, perils, settings, memory=10 ** 12, cpus=1), 1)
        self.check_equal("processors - 1", worker_count(names, perils, settings, memory=10 ** 12, cpus=4), 3)
        self.check_equal("number of perils", worker_count(names, perils, settings, memory=10 ** 12, cpus=64), 6)
        self.check_equal("memory bound", worker_count(names, perils, settings, memory=int(need * 4 / 0.5), cpus=64),
                         4)
        self.check_equal("memory short", worker_count(names, perils, settings, memory=need, cpus=64), 1)

    def test_pipeline_simulates_every_peril(self):
        """[SIM-010] The run simulates every calibrated peril and reports the scenario backtest

        Purpose: integration of the simulation in the run: number of simulated years
            from parameters.xlsx, one log line per peril and per scenario return period,
            SIM-PRECISION written to input_checks.csv.
        Source: migration plan (phase 4).
        Expected: with 10,000 simulated years, both perils simulated (log "Simulating
            10,000 years and downsizing to 1,000 catfile years for 2 peril(s)" and one backtest line per LoB and return period:
            RP1, RP2 and RP 200 when it is not RP2),
            SIM-PRECISION rows in input_checks.csv, exit code 0.
        """
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            write_peril(inputs / "first")
            write_peril(inputs / "second", parameters={"zone": "Germany"})
            write_run_settings(inputs, {"simulated_years": 10_000, "catfile_years": 1_000})
            output = Path(tmp) / "out"
            with self.assertLogs("multiline", level="INFO") as logs:
                exit_code = run(inputs, output_dir=output)
            with open(output / "input_checks.csv", encoding="utf-8") as handle:
                codes = [row["code"] for row in csv.DictReader(handle)]
        self.check_equal("exit code", exit_code, 0)
        self.check_true("simulation announced", any("Simulating 10,000 years and downsizing to 1,000 catfile years for 2 peril(s)" in line
                                                    for line in logs.output))
        backtest_lines = [line for line in logs.output if line.startswith("INFO") and ": RP " in line]
        self.check_equal("backtest lines (2 perils x 7: RP1, RP2 and RP 200 unless it is RP2)", len(backtest_lines), 14)
        self.check_true("SIM-PRECISION in input_checks.csv", "SIM-PRECISION" in codes, codes)


class TestParityWithR(TraceableTestCase):
    def test_oep_curves_of_the_r_test_runs(self):
        """[PAR-003] The Python simulation reproduces the full-size OEP curves of the R test runs

        Purpose: statistical parity with R on its own test runs: for every peril, LoB and
            the total, the loss that R simulated at a return period must be reached by the
            Python simulation in about years / RP years.
        Source: R full-size OEP curves (aep_oep.csv), scenario backtest
            (scenario_backtest.csv) and simulated correlations (correlation_backtest.csv)
            of the R test runs; tests/data/r_reference/<case>/<peril>/.
        Expected: for 8 perils x (total + LoBs) x 10 return periods (5 to 1,000), the
            two-sample z-score (both simulations are noisy) within +/-4.5 for the 185
            points with a loss above 0; same for the
            simulated scenario losses of R; R's simulated correlations within 4.5
            standard errors of the input. Liability_General: R's 2.849 M at RP 50 is
            consistent with the scenario 3 M (Monte Carlo noise, see validation/docs/r_bugs.md).
        """
        compared = 0
        for case, peril_name in r_test_run_perils():
            folder = R_REFERENCE / case / peril_name
            peril, calibration = calibrated(TEST_INPUTS / case / peril_name)
            result = simulate_peril(peril, calibration, R_YEARS)
            _, oep = result.annual()
            names = result.curve_names
            curve = pd.read_csv(folder / "aep_oep.csv").set_index("RP")
            for rp in CHECK_RETURN_PERIODS:
                p = 1.0 / rp
                for column, name in enumerate(names):
                    r_loss = float(curve.loc[rp, name])
                    if r_loss <= 0:
                        continue
                    reached = int(np.count_nonzero(oep[:, column] >= r_loss))
                    z_score = (reached - R_YEARS * p) / math.sqrt(2 * R_YEARS * p * (1 - p))
                    compared += 1
                    if abs(z_score) > Z_BOUND:
                        self.check_true(f"{case}/{peril_name} {name} RP {rp}: R loss {r_loss:,.0f}", False,
                                        f"z = {z_score:.2f}")
            backtest = pd.read_csv(folder / "scenario_backtest.csv")
            for row in backtest.itertuples():
                for rp, loss in ((row.RP1, row.Mod_Loss_RP1), (row.RP2, row.Mod_Loss_RP2)):
                    p = 1.0 / rp
                    reached = int(np.count_nonzero(oep[:, names.index(row.LoB)] >= loss * 1e6))
                    z_score = (reached - R_YEARS * p) / math.sqrt(2 * R_YEARS * p * (1 - p))
                    self.check_true(f"{case}/{peril_name} {row.LoB}: R simulated scenario loss at RP {rp:g} "
                                    f"({loss:.3f} M)", abs(z_score) <= Z_BOUND, f"z = {z_score:.2f}")
            correlation = pd.read_csv(folder / "correlation_backtest.csv", index_col=0)
            events = pd.read_csv(R_SIMULATION / "event_years.csv")
            events = float(events.loc[(events["case"] == case) & (events["peril"] == peril_name)
                                      & events["other_peril"].isna(), "events"].iloc[0])
            expected = peril.correlation.loc[correlation.index, correlation.columns].to_numpy()
            excess = np.abs(correlation.to_numpy() - expected) - Z_BOUND * np.maximum(
                (1 - expected ** 2) / math.sqrt(events), 1e-12)
            self.check_true(f"{case}/{peril_name}: R simulated correlations within 4.5 standard errors",
                            excess.max() <= 0, f"largest gap {np.abs(correlation.to_numpy() - expected).max():.4f}")
        self.check_equal("OEP points compared with R (loss > 0), all within +/-4.5", compared, 185)

        peril, calibration = calibrated(TEST_INPUTS / "multi_lob" / "Construction")
        lob = calibration.lobs["Liability_General"]
        from multiline.severity.oep import oep_return_period
        rp = float(oep_return_period(lob.frequency, lob.severity, 2_849_163.95869426))
        z_score = (R_YEARS / rp - R_YEARS / 50) / math.sqrt(R_YEARS / 50 * (1 - 1 / 50))
        self.check_true("Liability_General: R's 2.849 M at RP 50 is Monte Carlo noise (|z| < 3)", abs(z_score) < 3,
                        f"exact RP of 2.849 M: {rp:.2f}, z = {z_score:.2f}")


class TestSeedBug(TraceableTestCase):
    def test_perils_are_independent(self):
        """[BUG-007] Each peril has its own random stream: perils are not dependent through the seed

        Purpose: R calls set.seed(target year) before simulating every peril, so all
            perils of a year use the same random numbers. Each peril has its own
            frequency, but two perils with the same frequency law (e.g. both Poisson,
            whatever their means) draw their numbers of events from the same uniforms:
            the event years of the rarer peril are a subset of those of the other one,
            so the full-size simulations of perils that the model assumes independent
            are strongly dependent (the downsizing then removes the
            dependence from the ReMetrica catfiles, see validation/docs/r_bugs.md).
        Source: PS6_multiline_main_eframe_Local.R and 3-random_loss_generator.R
            (set.seed(I.Main$Target.year)); R test runs (event_years.csv, from the
            full-size catfiles).
        Expected: in R, for every pair of Poisson perils of a run, every year with an
            event of the rarer peril also has an event of the other one, and the numbers
            of events have a correlation above 0.75 (independence: about 0). In Python,
            the same pair (Aviation and Health-PA-WC of multi_peril) has as many common
            years as independent perils (z-score within +/-4.5) and a correlation within
            +/-0.01.
        """
        reference = pd.read_csv(R_SIMULATION / "event_years.csv")
        pairs = reference[reference["other_peril"].notna()]
        poisson = {(row.case, row.peril) for row in reference.itertuples() if pd.isna(row.other_peril)
                   and "p" not in pd.read_csv(R_REFERENCE / row.case / row.peril / "frequency.csv").columns}
        nested = 0
        for row in pairs.itertuples():
            if (row.case, row.peril) in poisson and (row.case, row.other_peril) in poisson:
                both, rarer = int(row.years_with_events_in_both), int(min(row.years_with_events,
                                                                         row.other_years_with_events))
                independent = row.years_with_events * row.other_years_with_events / row.years
                self.check_true(f"R {row.case}: {row.peril} / {row.other_peril} years with events in both",
                                both == rarer and row.count_correlation > 0.75,
                                f"{both:,} common years (rarer peril {rarer:,}; independent perils about "
                                f"{independent:,.0f}), correlation {row.count_correlation:.3f}")
                nested += 1
        self.check_equal("pairs of Poisson perils in the R test runs", nested, 4)

        simulated = {}
        for name in ("Aviation", "Health-PA-WC"):
            peril, calibration = calibrated(TEST_INPUTS / "multi_peril" / name)
            result = simulate_peril(peril, calibration, R_YEARS)
            simulated[name] = np.bincount(result.event_years - 1, minlength=R_YEARS)
        a, b = simulated["Aviation"], simulated["Health-PA-WC"]
        p = (a > 0).mean() * (b > 0).mean()
        both = int(((a > 0) & (b > 0)).sum())
        z_score = binomial_z(both, R_YEARS, p)
        self.check_true("Python Aviation / Health-PA-WC: common years as for independent perils",
                        abs(z_score) <= Z_BOUND, f"{both:,} common years, z = {z_score:.2f}")
        correlation = float(np.corrcoef(a, b)[0, 1])
        self.check_close("Python: correlation of the numbers of events", correlation, 0.0, abs_tol=0.01)
