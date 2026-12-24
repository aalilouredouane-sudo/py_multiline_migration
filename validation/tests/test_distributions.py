"""Severity distributions, frequency generating functions and OEP curves."""

import math
import unittest
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import integrate, stats

from multiline.frequency.laws import FrequencyModel, NEGATIVE_BINOMIAL, POISSON, peril_frequency, thin
from multiline.inputs.reading import find_peril_dirs, load_peril
from multiline.severity.laws import (Custom, GeneralizedPareto, Lognormal, ParetoRightTruncated, Weibull,
                                     from_r_parameters)
from multiline.severity.oep import oep_loss, oep_return_period
from converted_inputs import converted_test_cases
from tests.evidence import TraceableTestCase

DATA_DIR = Path(__file__).resolve().parent / "data"
R_DISTRIBUTIONS = DATA_DIR / "r_reference" / "distributions"

# Same table as validation/parity/dump_r_distributions.R (case custom_table)
CUSTOM_PERCENTILES = np.round(np.arange(0, 11) / 10, 10)
CUSTOM_LOSSES = np.array([2e5, 3e5, 5e5, 8e5, 1.2e6, 2e6, 3.5e6, 6e6, 1e7, 2e7, 5e7])

# Moments R computes wrongly (BUG-002): excluded from the parity test DST-003
R_MOMENT_BUGS = {("gpd_very_heavy", "variance"), ("rtp_alpha1", "variance"), ("rtp_alpha2", "variance")}
REL_TOL = 1e-12
PROBABILITY_ABS_TOL = 1e-14  # R computes small cdf values as 1 - (...): cancellation of ~1e-16


def r_number(text):
    return math.nan if pd.isna(text) or text == "NA" else float(text)


def read_reference(name):
    return pd.read_csv(R_DISTRIBUTIONS / name, dtype=str, keep_default_na=False)


def r_severities():
    """{case: severity} built from the parameters R used (severity.csv)."""
    table = read_reference("severity.csv")
    severities = {}
    for case, rows in table.groupby("case", sort=False):
        law = rows["law"].iloc[0]
        if law == "Custom":
            severities[case] = Custom(CUSTOM_PERCENTILES, CUSTOM_LOSSES)
            continue
        parameters = {f.split(":", 1)[1]: float(v) for f, v in zip(rows["function"], rows["value"])
                      if f.startswith("parameter:")}
        severities[case] = from_r_parameters(law, parameters)
    return severities


def r_frequencies():
    table = read_reference("frequency.csv")
    frequencies = {}
    for case, rows in table.groupby("case", sort=False):
        values = {f.split(":", 1)[1]: float(v) for f, v in zip(rows["function"], rows["value"])
                  if f.startswith("parameter:")}
        if rows["distribution"].iloc[0] == "Poisson":
            frequencies[case] = FrequencyModel(POISSON, values["mean"], values["mean"])
        else:
            r, p = values["r"], values["p"]
            mean = r * (1 - p) / p
            frequencies[case] = FrequencyModel(NEGATIVE_BINOMIAL, mean, mean / p)
    return frequencies


def scipy_reference(severity):
    """Independent implementation of the same law (scipy.stats), None for Custom."""
    if isinstance(severity, Lognormal):
        return stats.lognorm(s=severity.sdlog, loc=severity.threshold, scale=math.exp(severity.meanlog))
    if isinstance(severity, Weibull):
        return stats.weibull_min(c=severity.shape, loc=severity.threshold, scale=severity.scale)
    if isinstance(severity, GeneralizedPareto):
        return stats.genpareto(c=severity.xi, loc=severity.threshold, scale=severity.sigma)
    if isinstance(severity, ParetoRightTruncated):
        return stats.truncpareto(b=severity.alpha, c=severity.pml / severity.threshold, scale=severity.threshold)
    return None


class SeverityParityTest(TraceableTestCase):
    @classmethod
    def setUpClass(cls):
        cls.severities = r_severities()
        cls.reference = read_reference("severity.csv")

    def rows(self, function):
        return self.reference[self.reference["function"] == function]

    def test_quantiles_match_r(self):
        """[DST-001] Severity quantiles match the R tool

        Purpose: the quantile function turns the simulated uniforms into losses: it must give
            the same losses as R for every law.
        Source: R get.quantile (0-DistributionS4.R) evaluated by validation/parity/dump_r_distributions.R
            on 16 cases (3 Lognormal, 3 Weibull, 4 GPD with xi < 0, = 0, > 0, 5 Pareto RT with
            alpha = 0.7, 1, 1.5, 2, 3, 1 custom table) and 13 probabilities from 0 to 1:
            tests/data/r_reference/distributions/severity.csv.
        Expected: 208 values equal to R within 1e-10 (relative) or 1e-15 x the median of the
            law (absolute); infinite values where R gives Inf (p = 1, unbounded laws). The
            tolerance covers R's rounding: R computes log(1 - p) without log1p (p close to 0)
            and 1 - p (1 - (u/T)^alpha) with cancellation (Pareto RT, p close to 1). At
            p = 0.999999 for Pareto RT u = 1, T = 100, alpha = 3, R is 8.5e-12 off while
            Python equals the exact value 79.370065826376093 (40-digit decimal computation)
            within 1e-14.
        """
        rows = self.rows("quantile")
        self.check_equal("number of R values", len(rows), 16 * 13)
        for case, p, value in zip(rows["case"], rows["input"], rows["value"]):
            actual, expected = self.severities[case].quantile(float(p)), r_number(value)
            if math.isinf(expected):
                self.check_equal(f"{case}: quantile({p})", actual, expected)
            else:
                scale = abs(self.severities[case].quantile(0.5))
                self.check_close(f"{case}: quantile({p})", actual, expected, rel_tol=1e-10, abs_tol=1e-15 * scale)
        exact = 79.37006582637609328093695689038867  # Decimal, 40 digits: (1 - p (1 - 1e-6))^(-1/3)
        self.check_close("rtp_alpha3: quantile(0.999999) vs exact value",
                         self.severities["rtp_alpha3"].quantile(0.99999899999999997), exact, rel_tol=1e-14)

    def test_cdf_matches_r(self):
        """[DST-002] Severity cumulative distribution functions match the R tool

        Purpose: the cdf gives the return period of a loss (backtests, calibration of the
            Negative Binomial models); it must match R.
        Source: R get.cdf (0-DistributionS4.R) at the quantiles of each case strictly inside
            the support (tests/data/r_reference/distributions/severity.csv).
        Expected: equal to R within 1e-12 (relative) or 1e-14 (absolute, R computes small
            probabilities as 1 - (...)).
        """
        rows = self.rows("cdf")
        self.check_true("R values available", len(rows) > 150, len(rows))
        for case, x, value in zip(rows["case"], rows["input"], rows["value"]):
            self.check_close(f"{case}: cdf({x})", self.severities[case].cdf(float(x)), r_number(value),
                             rel_tol=REL_TOL, abs_tol=PROBABILITY_ABS_TOL)

    def test_moments_and_remetrica_parameters_match_r(self):
        """[DST-003] Severity moments and ReMetrica parameters match the R tool

        Purpose: the severity files read by ReMetrica (R "liability" export) must keep the
            same parameters; mean and variance feed the Lognormal ReMetrica parameters.
        Source: R get.mean, get.var, get.parameter(type = "liability") (0-DistributionS4.R);
            tests/data/r_reference/distributions/severity.csv.
        Expected: equal to R within 1e-12 (relative), except the 3 moments R computes wrongly
            (GPD variance for xi >= 1/2, Pareto RT variance for alpha = 1 and 2), checked
            in BUG-002; ReMetrica parameter names identical to R.
        """
        for function in ("mean", "variance"):
            for case, value in zip(self.rows(function)["case"], self.rows(function)["value"]):
                if (case, function) in R_MOMENT_BUGS:
                    continue
                actual = getattr(self.severities[case], function)()
                self.check_close(f"{case}: {function}", actual, r_number(value), rel_tol=REL_TOL)
        liability = self.reference[self.reference["function"].str.startswith("liability:")]
        for case, rows in liability.groupby("case", sort=False):
            expected = {f.split(":", 1)[1]: r_number(v) for f, v in zip(rows["function"], rows["value"])}
            actual = self.severities[case].remetrica_parameters()
            self.check_equal(f"{case}: ReMetrica parameter names", list(actual), list(expected))
            for name, value in expected.items():
                self.check_close(f"{case}: {name}", actual[name], value, rel_tol=REL_TOL)


class SeverityPropertiesTest(TraceableTestCase):
    @classmethod
    def setUpClass(cls):
        cls.severities = r_severities()

    def test_against_scipy(self):
        """[DST-004] Severity laws agree with an independent implementation (scipy.stats)

        Purpose: second, independent reference besides R: the formulas of each law are
            checked against the scipy.stats implementations.
        Source: scipy.stats lognorm, weibull_min, genpareto, truncpareto (scipy 1.11 or later);
            custom table: moments by numerical integration of the quantile function
            (scipy.integrate.quad).
        Expected: quantiles at 11 probabilities and cdf at these quantiles within 1e-10
            (relative) or 1e-14 (absolute); mean and variance within 1e-9 (relative), both inf
            when scipy says the moment does not exist. Cases: the 16 R cases plus a GPD with
            xi = 1.2 (infinite mean).
        """
        probabilities = np.array([1e-6, 0.001, 0.01, 0.1, 0.25, 0.5, 0.75, 0.9, 0.99, 0.999, 0.999999])
        cases = {**self.severities, "gpd_infinite_mean": GeneralizedPareto(1e6, 1.2, 1e6)}
        for case, severity in cases.items():
            reference = scipy_reference(severity)
            if reference is None:
                breaks = list(CUSTOM_PERCENTILES[1:-1])
                mean = integrate.quad(severity.quantile, 0, 1, points=breaks, limit=200)[0]
                second = integrate.quad(lambda p: severity.quantile(p) ** 2, 0, 1, points=breaks, limit=200)[0]
                self.check_close(f"{case}: mean (integration)", severity.mean(), mean, rel_tol=1e-9)
                self.check_close(f"{case}: variance (integration)", severity.variance(), second - mean ** 2,
                                 rel_tol=1e-9)
                continue
            quantiles = severity.quantile(probabilities)
            expected = reference.ppf(probabilities)
            for p, actual, value in zip(probabilities, quantiles, expected):
                self.check_close(f"{case}: quantile({p:g})", actual, value, rel_tol=1e-10)
            for x, actual, value in zip(quantiles, severity.cdf(quantiles), reference.cdf(quantiles)):
                self.check_close(f"{case}: cdf({x:.6g})", actual, value, rel_tol=1e-10, abs_tol=1e-14)
            for name in ("mean", "var"):
                value = float(getattr(reference, name)())
                actual = severity.mean() if name == "mean" else severity.variance()
                if math.isinf(value) or math.isnan(value):
                    self.check_equal(f"{case}: {name} does not exist", actual, math.inf)
                else:
                    self.check_close(f"{case}: {name}", actual, value, rel_tol=1e-9)

    def test_support_boundaries(self):
        """[DST-005] Severity functions behave correctly at and outside the support

        Purpose: the simulation and the backtests evaluate the laws at extreme points (losses
            below the threshold, beyond a bounded support, probabilities 0 and 1); no NaN or
            out-of-range value may appear there.
        Source: definition of a distribution function; R returned NaN or negative values for
            the GPD cdf outside its support (fixed, see multiline/severity/laws.py).
        Expected: cdf = 0 below and at the threshold, 1 at and above the upper bound (GPD with
            xi < 0, Pareto RT, custom), within [0, 1] everywhere; quantile(0) = threshold,
            quantile(1) = upper bound, also for a Pareto RT with (u/T)^alpha = 1e-20 where R
            returns Inf; quantile NaN for p < 0, p > 1 and NaN; scalars give floats, arrays
            give arrays.
        """
        for case, severity in self.severities.items():
            u, bound = severity.threshold, severity.upper_bound
            self.check_equal(f"{case}: cdf below threshold", severity.cdf(u - 1.0), 0.0)
            self.check_equal(f"{case}: cdf at threshold", severity.cdf(u), 0.0)
            self.check_close(f"{case}: quantile(0)", severity.quantile(0.0), u, rel_tol=1e-15)
            if math.isfinite(bound):
                self.check_equal(f"{case}: cdf at upper bound", severity.cdf(bound), 1.0)
                self.check_equal(f"{case}: cdf above upper bound", severity.cdf(bound * 2), 1.0)
                self.check_close(f"{case}: quantile(1)", severity.quantile(1.0), bound, rel_tol=1e-12)
            else:
                self.check_equal(f"{case}: quantile(1)", severity.quantile(1.0), math.inf)
            grid = np.concatenate([[u - 1, u], severity.quantile(np.linspace(0, 1, 101)), [u * 10 + 1e9]])
            values = severity.cdf(grid[np.isfinite(grid)])
            self.check_true(f"{case}: cdf within [0, 1]", np.all((values >= 0) & (values <= 1)), values.min())
            outside = severity.quantile(np.array([-0.1, 1.1, np.nan]))
            self.check_true(f"{case}: quantile NaN outside [0, 1]", np.all(np.isnan(outside)), str(outside))
            self.check_true(f"{case}: scalar -> float", isinstance(severity.quantile(0.5), float))
            self.check_true(f"{case}: array -> array", isinstance(severity.cdf(np.array([u + 1])), np.ndarray))
        steep = ParetoRightTruncated(1.0, 1e4, 5.0)  # (u/T)^alpha = 1e-20: R returns Inf at p = 1
        self.check_close("Pareto RT u=1 T=1e4 alpha=5: quantile(1) = PML", steep.quantile(1.0), 1e4, rel_tol=1e-15)

    def test_quantile_and_cdf_are_inverse(self):
        """[DST-006] Quantile and cdf are increasing and inverse of each other

        Purpose: losses simulated with the quantile function must follow the law given by the
            cdf (no inconsistency between the two implementations of a law).
        Source: definition of the quantile function, Q(F(x)) = x and F(Q(p)) = p for a
            continuous strictly increasing law.
        Expected: on 999 probabilities from 0.001 to 0.999, quantiles increasing and
            cdf(quantile(p)) = p within 1e-9 (absolute; rounding is amplified for very
            skewed laws such as Weibull shape 0.3) for every law.
        """
        probabilities = np.linspace(0.001, 0.999, 999)
        for case, severity in self.severities.items():
            quantiles = severity.quantile(probabilities)
            self.check_true(f"{case}: quantiles increasing", np.all(np.diff(quantiles) >= 0))
            error = np.max(np.abs(severity.cdf(quantiles) - probabilities))
            self.check_close(f"{case}: max |cdf(quantile(p)) - p|", error, 0.0, abs_tol=1e-9)

    def test_custom_table(self):
        """[DST-007] Custom tables interpolate linearly, also with flat parts

        Purpose: custom LoBs give their severity as a percentile table; repeated losses (a
            loss level reached by a range of percentiles) are allowed and must not break the
            cdf.
        Source: R get.quantile(Custom) (linear interpolation, approx); multiline/severity/laws.py.
        Expected: quantile between two points is the linear interpolation; with losses
            (1, 2, 2, 5) at percentiles (0, 0.4, 0.6, 1): quantile(0.5) = 2, cdf(2) = 0.6
            (end of the flat part), cdf(3.5) = 0.8, cdf below 1 = 0 and above 5 = 1;
            exact mean (1.5 x 0.4 + 2 x 0.2 + 3.5 x 0.4 = 2.4).
        """
        severity = Custom(CUSTOM_PERCENTILES, CUSTOM_LOSSES)
        self.check_close("quantile(0.15)", severity.quantile(0.15), (3e5 + 5e5) / 2, rel_tol=1e-15)
        flat = Custom([0, 0.4, 0.6, 1], [1, 2, 2, 5])
        self.check_equal("flat: quantile(0.5)", flat.quantile(0.5), 2.0)
        self.check_close("flat: cdf(2)", flat.cdf(2.0), 0.6, rel_tol=1e-15)
        self.check_close("flat: cdf(3.5)", flat.cdf(3.5), 0.8, rel_tol=1e-15)
        self.check_equal("flat: cdf(0.5)", flat.cdf(0.5), 0.0)
        self.check_equal("flat: cdf(6)", flat.cdf(6.0), 1.0)
        self.check_close("flat: mean", flat.mean(), 2.4, rel_tol=1e-15)

    def test_invalid_parameters_are_rejected(self):
        """[DST-008] Invalid law parameters are rejected with a clear message

        Purpose: a calibration bug must never produce a law with impossible parameters that
            would simulate garbage silently.
        Source: domain of each law (scale parameters > 0, PML above the threshold, increasing
            custom percentiles, non-decreasing custom losses).
        Expected: ValueError naming the law for sdlog = 0, Weibull shape < 0, GPD sigma = 0,
            Pareto RT PML <= threshold and alpha = 0, custom percentiles not increasing and
            custom losses decreasing.
        """
        cases = {
            "Lognormal sdlog 0": ("Lognormal", lambda: Lognormal(0, 1, 0)),
            "Weibull shape < 0": ("Weibull", lambda: Weibull(0, -1, 1)),
            "GPD sigma 0": ("Generalized Pareto", lambda: GeneralizedPareto(0, 0.1, 0)),
            "Pareto RT PML <= threshold": ("Pareto RT", lambda: ParetoRightTruncated(10, 10, 1)),
            "Pareto RT alpha 0": ("Pareto RT", lambda: ParetoRightTruncated(1, 10, 0)),
            "Custom percentiles not increasing": ("Custom", lambda: Custom([0, 0.5, 0.5, 1], [1, 2, 3, 4])),
            "Custom losses decreasing": ("Custom", lambda: Custom([0, 0.5, 1], [1, 3, 2])),
        }
        for label, (law, build) in cases.items():
            with self.assertRaises(ValueError) as raised:
                build()
            self.check_true(f"{label}: rejected, law named", str(raised.exception).startswith(law),
                            str(raised.exception))


class FrequencyFunctionsTest(TraceableTestCase):
    def test_generating_functions_match_r(self):
        """[FRQ-005] Frequency generating functions and parameters match the R tool

        Purpose: the OEP curve of a LoB is built from the probability generating function
            of its frequency and its inverse; both must match R.
        Source: R get.fmgf, get.Inv.fmgf, get.parameter (0-DistributionS4.R), evaluated by
            validation/parity/dump_r_distributions.R on 2 Poisson and 2 Negative Binomial cases
            (tests/data/r_reference/distributions/frequency.csv).
        Expected: pgf at 5 points and inverse pgf at 4 points within 1e-12 (relative);
            parameters (Poisson mean, NegBin r and p) and ReMetrica Mean, r and p within 1e-12;
            the ReMetrica NegBin export also holds the Variance R lost (BUG-004).
        """
        frequencies = r_frequencies()
        table = read_reference("frequency.csv")
        for case, function, x, value in zip(table["case"], table["function"], table["input"], table["value"]):
            model = frequencies[case]
            expected = r_number(value)
            if function in ("pgf", "inverse_pgf"):
                actual = getattr(model, function)(float(x))
                self.check_close(f"{case}: {function}({x})", actual, expected, rel_tol=REL_TOL, abs_tol=1e-15)
            elif function.startswith("parameter:"):
                actual = model.parameters()[function.split(":")[1]]
                self.check_close(f"{case}: {function}", actual, expected, rel_tol=REL_TOL)
            else:
                name = function.split(":")[1]
                exported = model.remetrica_parameters()
                actual = exported["Mean"] if name == "Mean" else exported[f"Param.NB.{name}"]
                self.check_close(f"{case}: ReMetrica {name}", actual, expected, rel_tol=REL_TOL)

    def test_generating_function_properties(self):
        """[FRQ-006] Generating function properties hold for both frequency laws

        Purpose: sanity of the formulas, independently of R.
        Source: definition of the probability generating function G(t) = E[t^N]: G(0) =
            P(N = 0), G(1) = 1, G'(1) = E[N]; scipy.stats poisson and nbinom for P(N = 0).
        Expected: G(0) = P(N = 0) from scipy, G(1) = 1, numerical derivative at 1 = mean
            (1e-6 relative), inverse_pgf(pgf(t)) = t on 50 points within 1e-12, for Poisson
            0.025 and 2, Negative Binomial mean 0.04 / variance 0.0566 and 3 / 10, and a thinned
            NegBin.
        """
        models = [peril_frequency(0.025, 0.025), peril_frequency(2, 2), peril_frequency(0.04, 0.0566),
                  peril_frequency(3, 10), thin(peril_frequency(0.08, 0.16), 0.5)]
        t = np.linspace(0, 1, 50)
        for model in models:
            label = f"{model.distribution} {model.mean:g}/{model.variance:g}"
            if model.distribution == POISSON:
                p0 = stats.poisson(model.mean).pmf(0)
            else:
                p0 = stats.nbinom(model.r, model.p).pmf(0)
            self.check_close(f"{label}: G(0)", model.pgf(0.0), p0, rel_tol=1e-12)
            self.check_close(f"{label}: G(1)", model.pgf(1.0), 1.0, rel_tol=1e-15)
            h = 1e-6
            derivative = (model.pgf(1.0) - model.pgf(1.0 - h)) / h
            self.check_close(f"{label}: G'(1)", derivative, model.mean, rel_tol=1e-5)
            error = np.max(np.abs(model.inverse_pgf(model.pgf(t)) - t))
            self.check_close(f"{label}: max |inverse(pgf(t)) - t|", error, 0.0, abs_tol=1e-12)


class OepTest(TraceableTestCase):
    def test_oep_matches_r(self):
        """[DST-009] OEP losses and return periods match the R tool

        Purpose: the theoretical OEP curve (loss at a return period and return period of a
            loss) is the basis of the calibration and of the scenario backtest.
        Source: R OEP_builder (1-generalfunctions.R) at return periods 10, 50, 100, 200, 250,
            1000 and get.RP.fct (0-DistributionS4.R) at the resulting losses, for 4
            frequencies x 16 severities (tests/data/r_reference/distributions/oep.csv).
        Expected: losses and return periods within 1e-10 (relative); a return period below the
            smallest feasible one gives NaN in both tools, except for the GPD where R returns a
            loss below the threshold (BUG-003).
        """
        frequencies, severities = r_frequencies(), r_severities()
        table = read_reference("oep.csv")
        compared = 0
        for fcase, scase, function, x, value in zip(table["frequency"], table["severity"], table["function"],
                                                    table["input"], table["value"]):
            frequency, severity = frequencies[fcase], severities[scase]
            expected = r_number(value)
            if function == "loss":
                actual = oep_loss(frequency, severity, float(x))
                if isinstance(severity, GeneralizedPareto) and math.isnan(actual):
                    continue  # BUG-003
                if math.isnan(expected) or math.isinf(expected):
                    self.check_equal(f"{fcase} x {scase}: loss({x})", str(actual), str(expected))
                else:
                    self.check_close(f"{fcase} x {scase}: loss({x})", actual, expected, rel_tol=1e-10)
            else:
                if float(x) <= severity.threshold:
                    continue  # R loss below the threshold (BUG-003)
                actual = oep_return_period(frequency, severity, float(x))
                self.check_close(f"{fcase} x {scase}: RP({x})", actual, expected, rel_tol=1e-10)
            compared += 1
        self.check_true("values compared", compared > 600, compared)

    def test_oep_properties(self):
        """[DST-010] OEP loss and return period are inverse; PML cap and feasibility limit

        Purpose: consistency of the OEP functions used by the calibration and the backtests.
        Source: OEP definition RP(x) = 1 / (1 - G(F(x))); smallest feasible return period
            1 / P(N >= 1) (multiline/frequency/laws.py, CHK-FEASIBILITY).
        Expected: return_period(loss(RP)) = RP within 1e-9 for RP from 50 to 10,000; the loss
            is capped at the PML and the return period of the PML is inf; at the smallest
            feasible return period the severity probability is 0 (inverse_pgf(P(N = 0)) = 0
            within 1e-12, loss = threshold); just above it the loss is finite and above the
            threshold; below it the loss is NaN.
        """
        frequency = thin(peril_frequency(0.08, 0.16), 0.25)
        severity = Lognormal(1e6, 15.4, 1.48)
        return_periods = np.array([50, 100, 200, 250, 1000, 10_000])
        back = oep_return_period(frequency, severity, oep_loss(frequency, severity, return_periods))
        for rp, value in zip(return_periods, back):
            self.check_close(f"RP {rp}: round trip", value, rp, rel_tol=1e-9)
        pml = float(oep_loss(frequency, severity, 200))
        capped = oep_loss(frequency, severity, [100, 200, 1000], pml=pml)
        self.check_equal("losses above the PML capped", [float(capped[1]), float(capped[2])], [pml, pml])
        self.check_true("loss below the PML unchanged", capped[0] < pml, capped[0])
        self.check_equal("return period of the PML", oep_return_period(frequency, severity, pml, pml=pml), math.inf)
        minimum = 1 / frequency.probability_of_at_least_one_event()
        self.check_close("severity probability at the smallest feasible RP",
                         frequency.inverse_pgf(frequency.probability_of_no_event()), 0.0, abs_tol=1e-12)
        self.check_equal("loss at severity probability 0", severity.quantile(0.0), severity.threshold)
        above = oep_loss(frequency, severity, minimum * 1.001)
        self.check_true("loss just above the smallest feasible RP", severity.threshold < above < math.inf, above)
        self.check_true("loss below the smallest feasible RP is NaN",
                        math.isnan(oep_loss(frequency, severity, minimum * 0.9)))


class ParityWithRRunsTest(TraceableTestCase):
    def test_theoretical_backtest_losses_match_r_runs(self):
        """[PAR-001] Theoretical 200-year losses match the R runs for every LoB

        Purpose: chain check on real runs: inputs read by Python, LoB frequency thinned by
            Python and R's fitted severity give the same theoretical loss as the R scenario
            backtest.
        Source: R runs of the 3 test cases: Loss_RP_Criterion of the scenario backtest
            (3-random_loss_generator.R: quantile at the 200-year OEP of the LoB, capped by the
            PML, in millions) in tests/data/r_reference/*/*/scenario_backtest.csv; R chosen
            severity parameters in severity_fits.csv; custom LoBs use their input table.
        Expected: for every LoB of every peril (20 LoBs) the Python loss equals R within 1e-12
            (relative; R values written with 15 significant digits).
        """
        compared = 0
        for case_dir in sorted(converted_test_cases().iterdir()):
            for peril_dir in find_peril_dirs(case_dir):
                reference = DATA_DIR / "r_reference" / case_dir.name / peril_dir.name
                backtest = pd.read_csv(reference / "scenario_backtest.csv").set_index("LoB")
                fits = pd.read_csv(reference / "severity_fits.csv")
                chosen = fits[fits["chosen"]]
                peril, _ = load_peril(peril_dir)
                peril_freq = peril_frequency(peril.parameters.frequency_mean, peril.parameters.frequency_variance)
                for name, lob in peril.lobs.items():
                    if lob.is_custom:
                        severity = Custom(lob.custom_percentiles, lob.custom_losses)
                    else:
                        rows = chosen[chosen["lob"] == name]
                        severity = from_r_parameters(rows["severity_class"].iloc[0],
                                                     dict(zip(rows["parameter"], rows["value"])))
                    frequency = thin(peril_freq, lob.miss_factor)
                    actual = oep_loss(frequency, severity, 200, pml=lob.pml) / 1e6
                    expected = backtest.loc[name, "Loss_RP_Criterion"]
                    self.check_close(f"{case_dir.name}/{peril_dir.name}/{name}: 200-year loss (M)", actual, expected,
                                     rel_tol=1e-12)
                    compared += 1
        self.check_equal("LoBs compared", compared, 20)


class RBugsTest(TraceableTestCase):
    def test_r_moment_bugs_are_fixed(self):
        """[BUG-002] Severity moments R computed wrongly are correct in Python

        Purpose: R's get.var returned a negative variance for the GPD with xi >= 1/2 and the
            Pareto RT with alpha = 1, and NA for alpha = 2 (division by zero). These values
            reach the outputs only through the severity statistics, but must be right.
        Source: R values in tests/data/r_reference/distributions/severity.csv (gpd_very_heavy,
            rtp_alpha1, rtp_alpha2); correct values from scipy.stats (genpareto, truncpareto)
            and from the closed forms E[X^2] = u T (alpha = 1) and 2 u^2 ln(T/u) / (1 - (u/T)^2)
            (alpha = 2).
        Expected: R values negative or NA (bug reproduced from the reference); Python: GPD
            xi = 0.8 variance inf; Pareto RT variances equal to scipy and to the closed forms
            within 1e-10 (relative) and positive.
        """
        severities = r_severities()
        table = read_reference("severity.csv")
        reference = table[table["function"].isin(["mean", "variance"])].set_index(["case", "function"])["value"]
        for case, function in sorted(R_MOMENT_BUGS):
            r_value = r_number(reference[(case, function)])
            self.check_true(f"{case}: R {function} wrong (negative or NA)", math.isnan(r_value) or r_value < 0, r_value)
        self.check_equal("GPD xi = 0.8: variance", severities["gpd_very_heavy"].variance(), math.inf)
        for case, closed_form in (("rtp_alpha1", lambda u, t: u * t),
                                  ("rtp_alpha2", lambda u, t: 2 * u * u * math.log(t / u) / (1 - (u / t) ** 2))):
            severity = severities[case]
            expected = closed_form(severity.threshold, severity.pml) - severity.mean() ** 2
            self.check_close(f"{case}: variance (closed form)", severity.variance(), expected, rel_tol=1e-10)
            self.check_close(f"{case}: variance (scipy)", severity.variance(), scipy_reference(severity).var(),
                             rel_tol=1e-10)
            self.check_true(f"{case}: variance > 0", severity.variance() > 0, severity.variance())

    def test_r_gpd_infeasible_return_period(self):
        """[BUG-003] A return period below the feasible minimum gives no loss, for every law

        Purpose: R's GPD quantile accepted negative probabilities: for a return period below
            the smallest feasible one it returned a loss below the threshold (even negative)
            instead of NA like the other laws. Such a value could reach the backtest.
        Source: R OEP_builder at return period 10 with LoB frequencies of smallest feasible
            return period 30 and 40.5 (tests/data/r_reference/distributions/oep.csv).
        Expected: R gives a finite loss below the threshold for the 4 GPD cases and both LoB
            frequencies; Python gives NaN for all of them.
        """
        frequencies, severities = r_frequencies(), r_severities()
        table = read_reference("oep.csv")
        rows = table[(table["function"] == "loss") & (table["input"] == "10")
                     & table["frequency"].str.endswith("_lob") & table["severity"].str.startswith("gpd")]
        self.check_equal("R cases", len(rows), 8)
        for fcase, scase, value in zip(rows["frequency"], rows["severity"], rows["value"]):
            severity = severities[scase]
            r_value = r_number(value)
            self.check_true(f"{fcase} x {scase}: R loss below the threshold", r_value < severity.threshold, r_value)
            self.check_true(f"{fcase} x {scase}: Python loss NaN",
                            math.isnan(oep_loss(frequencies[fcase], severity, 10.0)))

    def test_r_negative_binomial_export_variance(self):
        """[BUG-004] The Negative Binomial ReMetrica export keeps its variance

        Purpose: R's get.var read a misspelt slot ("sr") for the Negative Binomial, so the
            Variance column silently disappeared from Frequency.csv.
        Source: R get.parameter(type = "liability") on NegBin cases
            (tests/data/r_reference/distributions/frequency.csv): names Mean, r, p only.
        Expected: R export without Variance; Python export Mean, Variance, Param.NB.r,
            Param.NB.p with Variance = r (1 - p) / p^2 = input variance (1e-12 relative).
        """
        table = read_reference("frequency.csv")
        r_names = table[(table["case"] == "negbin_high") & table["function"].str.startswith("liability:")]["function"]
        self.check_equal("R export names", [name.split(":")[1] for name in r_names], ["Mean", "r", "p"])
        model = peril_frequency(3, 10)
        exported = model.remetrica_parameters()
        self.check_equal("Python export names", list(exported), ["Mean", "Variance", "Param.NB.r", "Param.NB.p"])
        r, p = exported["Param.NB.r"], exported["Param.NB.p"]
        self.check_close("Variance = r (1 - p) / p^2", exported["Variance"], r * (1 - p) / p ** 2, rel_tol=1e-12)
        self.check_close("Variance = input variance", exported["Variance"], 10.0, rel_tol=1e-12)


if __name__ == "__main__":
    unittest.main()
