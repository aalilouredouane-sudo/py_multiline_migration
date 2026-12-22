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

from multiline.calibration import calibrate_peril
from multiline.frequency import NEGATIVE_BINOMIAL, POISSON, FrequencyModel
from multiline.inputs import load_peril
from multiline.issues import IssueLog
from multiline.pipeline import run
from multiline.simulation import (
    CURVE_RETURN_PERIODS,
    TOTAL,
    SimulationResult,
    check_backtest,
    copula_factor,
    curves,
    peril_seed,
    r_quantile_type4,
    scenario_backtest,
    simulate_counts,
    simulate_peril,
)
from tests.builders import BASE_CUSTOM, modified_lobs, write_peril, write_run_settings
from tests.evidence import TraceableTestCase

DATA_DIR = Path(__file__).resolve().parent / "data"
R_REFERENCE = DATA_DIR / "r_reference"
R_SIMULATION = R_REFERENCE / "simulation"
TEST_INPUTS = DATA_DIR / "inputs"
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
            frequency (Poisson, or Negative Binomial with R's size / prob parameters).
        Source: 3-random_loss_generatorfunctions.R (multiline_losses: get.random.number
            -> rpois / rnbinom); frozen event years of the R test runs
            (tests/data/r_reference/simulation/event_years.csv, tools/extract_r_event_years.py).
        Expected: for 4 frequencies (Poisson 0.1 and 3, Negative Binomial 0.08 / 0.12 and
            1 / 4) and 1,000,000 years, the share of years with 0, 1, 2 and 3 or more
            events and the mean number of events within 4.5 standard deviations of the
            exact model; the R test runs pass the same check on their mean.
        """
        years = 1_000_000
        for seed, frequency in enumerate((FrequencyModel(POISSON, 0.1, 0.1), FrequencyModel(POISSON, 3.0, 3.0),
                                          FrequencyModel(NEGATIVE_BINOMIAL, 0.08, 0.12),
                                          FrequencyModel(NEGATIVE_BINOMIAL, 1.0, 4.0))):
            counts = simulate_counts(frequency, years, np.random.default_rng(seed))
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
            tests/data/r_reference/simulation/quantiles.csv (tools/dump_r_quantiles.R):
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
            of the calibrated laws (multiline.oep).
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
            consistent with the scenario 3 M (Monte Carlo noise, see docs/r_bugs.md).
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
        from multiline.oep import oep_return_period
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
            dependence from the ReMetrica catfiles, see docs/r_bugs.md).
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
