"""Compare the Python distributions with the R tool on a large grid of cases, write an Excel report.

Three values per comparison:
    R       the legacy R functions (0-DistributionS4.R, 1-generalfunctions.R), run with Rscript
    Python  multiline.severity.laws, multiline.frequency.laws, multiline.severity.oep
    Exact   the same formula computed with 50 significant digits (mpmath), from the same
            double-precision inputs: the arbiter when R and Python differ

Every comparison gets a status: identical, equal within tolerance, or a difference
explained by a documented category (R bug, R rounding, value undefined in R). Any other
difference is reported as UNEXPLAINED. Python is also checked against the exact value.

Usage:
    python3 validation/parity/compare_distributions_with_r.py [--r-functions <folder>] [--output <folder>]

Requires R (Rscript) and the Python package mpmath.
"""

import argparse
import math
import os
import platform
import subprocess
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # validation/: folders of the repository
import paths  # noqa: E402
REPO_DIR = paths.REPO_DIR

import mpmath  # noqa: E402
from mpmath import mp, mpf  # noqa: E402
from openpyxl import load_workbook  # noqa: E402
from openpyxl.styles import Alignment, Font, PatternFill  # noqa: E402
from openpyxl.utils import get_column_letter  # noqa: E402

from converted_inputs import converted_test_cases  # noqa: E402
from multiline import __version__  # noqa: E402
from multiline.frequency.laws import FrequencyModel, NEGATIVE_BINOMIAL, POISSON, peril_frequency, thin  # noqa: E402
from multiline.inputs.reading import find_peril_dirs, load_peril  # noqa: E402
from multiline.severity.laws import (Custom, GeneralizedPareto, Lognormal, ParetoRightTruncated, Weibull,  # noqa: E402
                                     from_r_parameters)
from multiline.severity.oep import oep_loss, oep_return_period  # noqa: E402

DEFAULT_R_FUNCTIONS = paths.R_FUNCTIONS_DIR
DEFAULT_OUTPUT = paths.OUTPUT_ROOT / "parity"
mp.dps = 50

# Tolerances
AMOUNT_REL_TOL = 1e-10       # R vs Python and Python vs exact, amounts and moments (relative)
PROBABILITY_ABS_TOL = 1e-13  # R vs Python and Python vs exact, probabilities (absolute)

PROBABILITIES = [0.0, 1e-12, 1e-9, 1e-6, 1e-4, 1e-3, 0.01, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8,
                 0.9, 0.95, 0.99, 0.999, 1 - 1e-4, 1 - 1e-6, 1 - 1e-9, 1 - 1e-12, 1.0]
INVALID_PROBABILITIES = [-0.1, 1.1]
RETURN_PERIODS = [2, 5, 10, 20, 50, 100, 200, 250, 500, 1000, 10_000]
PGF_POINTS = [0.0, 1e-6, 0.1, 0.3, 0.5, 0.7, 0.9, 0.99, 0.999, 1.0]
INVERSE_PGF_POINTS = [0.5, 0.9, 0.95, 0.98, 0.99, 0.995, 0.999, 0.9999, 1.0]

R_CLASS = {Lognormal: "lnorm", Weibull: "Weibull", GeneralizedPareto: "GPareto",
           ParetoRightTruncated: "RTPareto", Custom: "Custom"}
LAW_LABEL = {"lnorm": "Lognormal", "Weibull": "Weibull", "GPareto": "Generalized Pareto",
             "RTPareto": "Pareto RT", "Custom": "Custom"}

# ------------------------------------------------------------------------------------ grid

CUSTOM_TABLES = {
    "linear_11": (np.linspace(0, 1, 11), np.linspace(1e5, 1e7, 11)),
    "convex_11": (np.linspace(0, 1, 11), np.array([2e5, 3e5, 5e5, 8e5, 1.2e6, 2e6, 3.5e6, 6e6, 1e7, 2e7, 5e7])),
    "two_points": (np.array([0.0, 1.0]), np.array([1e6, 5e7])),
    "uneven": (np.array([0, 0.5, 0.9, 0.99, 0.999, 1]), np.array([1e5, 1e6, 5e6, 2e7, 6e7, 1e8])),
    "flat_middle": (np.array([0, 0.3, 0.6, 0.8, 1]), np.array([1e5, 1e6, 1e6, 4e6, 1e7])),
    "flat_end": (np.array([0, 0.5, 0.9, 1]), np.array([1e5, 2e6, 5e6, 5e6])),
    "fine_101": (np.linspace(0, 1, 101), 1e5 * np.exp(np.linspace(0, 7, 101))),
    "small_amounts": (np.array([0, 0.25, 0.5, 0.75, 1]), np.array([1.0, 1.5, 3.0, 7.0, 20.0])),
}


def severity_grid():
    """{case name: Python severity} covering every law over a wide parameter range."""
    cases = {}
    for u in (0.0, 1e3, 1e5, 1e6, 1e7):
        for meanlog in (0.0, 5.0, 10.0, 14.0, 16.0, 18.0):
            for sdlog in (0.1, 0.5, 1.0, 1.5, 2.0, 3.0):
                cases[f"LN u={u:g} m={meanlog:g} s={sdlog:g}"] = Lognormal(u, meanlog, sdlog)
    for u in (0.0, 1e5, 1e6):
        for shape in (0.2, 0.3, 0.5, 0.8, 1.0, 1.5, 2.0, 3.0, 5.0):
            for scale in (1.0, 1e4, 1e6, 1e7):
                cases[f"WB u={u:g} k={shape:g} c={scale:g}"] = Weibull(u, shape, scale)
    for u in (0.0, 1e5, 1e6):
        for xi in (-0.9, -0.5, -0.2, -1e-3, 0.0, 1e-3, 0.2, 0.4, 0.5, 0.6, 0.8, 1.0, 1.2, 2.0):
            for sigma in (1.0, 1e5, 1e6, 1e7):
                cases[f"GPD u={u:g} xi={xi:g} s={sigma:g}"] = GeneralizedPareto(u, xi, sigma)
    for u in (1.0, 1e5, 1e6):
        for ratio in (2.0, 10.0, 100.0, 1e3, 1e4):
            for alpha in (0.1, 0.3, 0.5, 0.7, 1.0, 1.5, 2.0, 2.5, 3.0, 5.0):
                cases[f"RTP u={u:g} T/u={ratio:g} a={alpha:g}"] = ParetoRightTruncated(u, u * ratio, alpha)
    for name, (percentiles, losses) in CUSTOM_TABLES.items():
        cases[f"CUS {name}"] = Custom(percentiles, losses)
    return cases


def frequency_grid():
    cases = {}
    for mean in (0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0):
        cases[f"POI m={mean:g}"] = FrequencyModel(POISSON, mean, mean)
    for mean in (0.01, 0.04, 0.1, 0.5, 1.0, 3.0, 10.0):
        for ratio in (1.1, 1.5, 2.0, 5.0, 20.0):
            cases[f"NB m={mean:g} v/m={ratio:g}"] = FrequencyModel(NEGATIVE_BINOMIAL, mean, mean * ratio)
    return cases


def oep_subset(severities, frequencies):
    """A spread of severities (every k-th case of each law) and frequencies for the OEP grid."""
    by_law = {}
    for name, severity in severities.items():
        by_law.setdefault(R_CLASS[type(severity)], []).append(name)
    chosen = []
    for names in by_law.values():
        step = max(1, len(names) // 10)
        chosen += names[::step][:10]
    freq_names = [n for n in frequencies if n.startswith("POI")] + \
                 [n for n in frequencies if n.startswith("NB") and ("v/m=1.5" in n or "v/m=20" in n)]
    return chosen, freq_names


# ------------------------------------------------------------------------------------ exact values

def m(x):
    return mpf(float(x))


def exact_quantile(sev, p):
    p = m(p)
    if p < 0 or p > 1:
        return mpf("nan")
    if isinstance(sev, Lognormal):
        if p == 0:
            return m(sev.threshold)
        if p == 1:
            return mpf("inf")
        return m(sev.threshold) + mpmath.exp(m(sev.meanlog) + m(sev.sdlog) * mpmath.sqrt(2) * mpmath.erfinv(2 * p - 1))
    if isinstance(sev, Weibull):
        if p == 1:
            return mpf("inf")
        return m(sev.threshold) + m(sev.scale) * (-mpmath.log(1 - p)) ** (1 / m(sev.shape))
    if isinstance(sev, GeneralizedPareto):
        u, xi, s = m(sev.threshold), m(sev.xi), m(sev.sigma)
        if p == 1:
            return u - s / xi if xi < 0 else mpf("inf")
        if xi == 0:
            return u - s * mpmath.log(1 - p)
        return u + s * ((1 - p) ** (-xi) - 1) / xi
    if isinstance(sev, ParetoRightTruncated):
        u, t, a = m(sev.threshold), m(sev.pml), m(sev.alpha)
        return u * (1 - p * (1 - (u / t) ** a)) ** (-1 / a)
    pc, ls = [m(v) for v in sev.percentiles], [m(v) for v in sev.losses]
    for i in range(len(pc) - 1):
        if pc[i] <= p <= pc[i + 1]:
            return ls[i] + (p - pc[i]) / (pc[i + 1] - pc[i]) * (ls[i + 1] - ls[i])
    return mpf("nan")


def exact_cdf(sev, x):
    x = m(x)
    if isinstance(sev, Custom):
        pc, ls = [m(v) for v in sev.percentiles], [m(v) for v in sev.losses]
        if x < ls[0]:
            return mpf(0)
        if x >= ls[-1]:
            return mpf(1)
        i = max(k for k in range(len(ls)) if ls[k] <= x)  # right-continuous at flat parts
        return pc[i] + (x - ls[i]) / (ls[i + 1] - ls[i]) * (pc[i + 1] - pc[i])
    u = m(sev.threshold)
    if x <= u:
        return mpf(0)
    if isinstance(sev, Lognormal):
        return mpmath.ncdf((mpmath.log(x - u) - m(sev.meanlog)) / m(sev.sdlog))
    if isinstance(sev, Weibull):
        return 1 - mpmath.exp(-((x - u) / m(sev.scale)) ** m(sev.shape))
    if isinstance(sev, GeneralizedPareto):
        xi, s = m(sev.xi), m(sev.sigma)
        z = (x - u) / s
        if xi == 0:
            return 1 - mpmath.exp(-z)
        if xi < 0 and x >= u - s / xi:
            return mpf(1)
        return 1 - (1 + xi * z) ** (-1 / xi)
    t, a = m(sev.pml), m(sev.alpha)
    if x >= t:
        return mpf(1)
    return (1 - (u / x) ** a) / (1 - (u / t) ** a)


def exact_raw_moments(sev):
    """(E[X], E[X^2])."""
    if isinstance(sev, Lognormal):
        u, mu, s = m(sev.threshold), m(sev.meanlog), m(sev.sdlog)
        e1 = mpmath.exp(mu + s * s / 2)
        e2 = mpmath.exp(2 * mu + 2 * s * s)
        return u + e1, u * u + 2 * u * e1 + e2
    if isinstance(sev, Weibull):
        u, k, c = m(sev.threshold), m(sev.shape), m(sev.scale)
        e1, e2 = c * mpmath.gamma(1 + 1 / k), c * c * mpmath.gamma(1 + 2 / k)
        return u + e1, u * u + 2 * u * e1 + e2
    if isinstance(sev, GeneralizedPareto):
        u, xi, s = m(sev.threshold), m(sev.xi), m(sev.sigma)
        mean = u + s / (1 - xi) if xi < 1 else mpf("inf")
        var = s * s / ((1 - xi) ** 2 * (1 - 2 * xi)) if xi < mpf("0.5") else mpf("inf")
        return mean, (var + mean * mean if mpmath.isfinite(var) else mpf("inf"))
    if isinstance(sev, ParetoRightTruncated):
        u, t, a = m(sev.threshold), m(sev.pml), m(sev.alpha)
        scale = a * u ** a / (1 - (u / t) ** a)

        def raw(k):
            return scale * mpmath.log(t / u) if a == k else scale * (t ** (k - a) - u ** (k - a)) / (k - a)
        return raw(1), raw(2)
    pc, ls = [m(v) for v in sev.percentiles], [m(v) for v in sev.losses]
    e1 = sum((pc[i + 1] - pc[i]) * (ls[i] + ls[i + 1]) / 2 for i in range(len(pc) - 1))
    e2 = sum((pc[i + 1] - pc[i]) * (ls[i] ** 2 + ls[i] * ls[i + 1] + ls[i + 1] ** 2) / 3 for i in range(len(pc) - 1))
    return e1, e2


def exact_moment(sev, name):
    e1, e2 = exact_raw_moments(sev)
    if name == "mean":
        return e1
    return e2 - e1 * e1 if mpmath.isfinite(e2) else mpf("inf")


def exact_liability(sev, name):
    if isinstance(sev, Lognormal):
        return {"M_RM": exact_moment(sev, "mean") - m(sev.threshold),
                "SD_RM": mpmath.sqrt(exact_moment(sev, "variance")), "Position_RM": m(sev.threshold)}[name]
    if isinstance(sev, Weibull):
        return {"Scale_RM": m(sev.scale) ** (-m(sev.shape)), "Shape_RM": m(sev.shape),
                "Position_RM": m(sev.threshold)}[name]
    if isinstance(sev, GeneralizedPareto):
        return {"Scale_RM": m(sev.sigma), "Shape_RM": m(sev.xi), "Position_RM": m(sev.threshold)}[name]
    return {"Alpha_RM": m(sev.alpha), "Maximum_RM": m(sev.pml), "Minimum_RM": m(sev.threshold)}[name]


def exact_frequency_parameters(freq):
    if freq.distribution == POISSON:
        return {"lambda": m(freq.mean)}
    mean, variance = m(freq.mean), m(freq.variance)
    p = mean / variance
    return {"r": mean * p / (1 - p), "p": p}


def exact_pgf(freq, t):
    t, e = m(t), exact_frequency_parameters(freq)
    if freq.distribution == POISSON:
        return mpmath.exp(e["lambda"] * (t - 1))
    return (e["p"] / (1 - (1 - e["p"]) * t)) ** e["r"]


def exact_inverse_pgf(freq, y):
    y, e = m(y), exact_frequency_parameters(freq)
    if freq.distribution == POISSON:
        return 1 + mpmath.log(y) / e["lambda"]
    root = y ** (1 / e["r"])
    return (root - e["p"]) / ((1 - e["p"]) * root)


def exact_frequency_liability(freq, name):
    e = exact_frequency_parameters(freq)
    if freq.distribution == POISSON:
        return {"Mean": m(freq.mean)}[name]
    return {"Mean": m(freq.mean), "Variance": m(freq.variance), "Param.NB.r": e["r"], "Param.NB.p": e["p"]}[name]


def exact_oep_loss(freq, sev, rp):
    t = exact_inverse_pgf(freq, 1 - 1 / m(rp))
    return mpf("nan") if t < 0 else exact_quantile(sev, t)


def exact_return_period(freq, sev, x):
    return 1 / (1 - exact_pgf(freq, exact_cdf(sev, x)))


# ------------------------------------------------------------------------------------ requests

def build_requests(severities, frequencies):
    rows = []

    def add(kind, severity, frequency, function, x, value_type):
        rows.append({"id": len(rows) + 1, "kind": kind, "severity": severity, "frequency": frequency,
                     "function": function, "input": "" if x is None else float(x).hex(), "value_type": value_type})

    for name, sev in severities.items():
        for p in PROBABILITIES + INVALID_PROBABILITIES:
            add("severity", name, "", "quantile", p, "amount")
        points = [q for q in sev.quantile(np.array(PROBABILITIES[1:-1])) if np.isfinite(q)]
        points += [sev.threshold - 1.0, sev.threshold]
        if math.isfinite(sev.upper_bound):
            points += [sev.upper_bound, sev.upper_bound * 2]
        for x in sorted(set(points)):
            add("severity", name, "", "cdf", x, "probability")
        if not isinstance(sev, Custom):
            add("severity", name, "", "mean", None, "amount")
            add("severity", name, "", "variance", None, "amount")
            for key in sev.remetrica_parameters():
                add("severity", name, "", f"liability:{key}", None, "amount")
    for name, freq in frequencies.items():
        for t in PGF_POINTS:
            add("frequency", "", name, "pgf", t, "probability")
        for y in INVERSE_PGF_POINTS:
            add("frequency", "", name, "inverse_pgf", y, "probability")
        for key in freq.remetrica_parameters():
            add("frequency", "", name, f"liability:{key}", None, "amount")
    sev_names, freq_names = oep_subset(severities, frequencies)
    for fname in freq_names:
        for sname in sev_names:
            freq, sev = frequencies[fname], severities[sname]
            for rp in RETURN_PERIODS:
                add("oep", sname, fname, "loss", rp, "amount")
            losses = oep_loss(freq, sev, RETURN_PERIODS)
            if not isinstance(sev, Custom):
                for x in losses[np.isfinite(losses) & (losses > sev.threshold)]:
                    add("oep", sname, fname, "return_period", x, "amount")
    return pd.DataFrame(rows)


def python_value(request, severities, frequencies):
    sev = severities.get(request["severity"])
    freq = frequencies.get(request["frequency"])
    function, x = request["function"], float.fromhex(request["input"]) if request["input"] else None
    if request["kind"] == "severity":
        if function == "quantile":
            return sev.quantile(x)
        if function == "cdf":
            return sev.cdf(x)
        if function in ("mean", "variance"):
            return getattr(sev, function)()
        return sev.remetrica_parameters()[function.split(":", 1)[1]]
    if request["kind"] == "frequency":
        if function in ("pgf", "inverse_pgf"):
            return getattr(freq, function)(x)
        return freq.remetrica_parameters()[function.split(":", 1)[1]]
    if function == "loss":
        return oep_loss(freq, sev, x)
    return oep_return_period(freq, sev, x)


def exact_value(request, severities, frequencies):
    sev = severities.get(request["severity"])
    freq = frequencies.get(request["frequency"])
    function, x = request["function"], float.fromhex(request["input"]) if request["input"] else None
    if request["kind"] == "severity":
        if function == "quantile":
            return exact_quantile(sev, x)
        if function == "cdf":
            return exact_cdf(sev, x)
        if function in ("mean", "variance"):
            return exact_moment(sev, function)
        return exact_liability(sev, function.split(":", 1)[1])
    if request["kind"] == "frequency":
        if function == "pgf":
            return exact_pgf(freq, x)
        if function == "inverse_pgf":
            return exact_inverse_pgf(freq, x)
        return exact_frequency_liability(freq, function.split(":", 1)[1])
    if function == "loss":
        return exact_oep_loss(freq, sev, x)
    return exact_return_period(freq, sev, x)


# ------------------------------------------------------------------------------------ comparison

ROUNDING_LIMIT = 1e-6  # R deviation from the exact value up to which an R difference is called rounding

CATEGORIES = {
    "Identical": "Same value in R and Python (bit for bit, or both NaN, or the same infinity).",
    "Equal within tolerance": f"Relative difference <= {AMOUNT_REL_TOL:g} (amounts) or absolute difference <= "
                              f"{PROBABILITY_ABS_TOL:g} (probabilities; relative beyond [-1, 1]): floating-point "
                              "rounding.",
    "R rounding": f"R and Python differ beyond the tolerance; Python equals the exact value, R deviates from it by at "
                  f"most {ROUNDING_LIMIT:g} (relative for amounts, absolute for probabilities): R formula slightly "
                  "less accurate (e.g. log(1 - p) without log1p, 1 - exp(-z) without expm1, mean - threshold).",
    "R cancellation in a formula": f"Python equals the exact value, R deviates by more than {ROUNDING_LIMIT:g} "
                                   "through a catastrophic cancellation: GPD quantile for xi close to 0 at very small "
                                   "probabilities ((1 - p)^-xi - 1 with both terms close to 1); Pareto RT quantile "
                                   "close to p = 1 when (u/T)^alpha is tiny (R exceeds the PML, even returns Inf at "
                                   "p = 1 when (u/T)^alpha < 1e-16; the simulation caps the losses at the PML "
                                   "anyway).",
    "R GPD cdf outside the support": "GPD cdf below the threshold or beyond the upper bound (xi < 0): R evaluates the "
                                     "formula outside its domain and returns NaN or values outside [0, 1] (up to "
                                     "1e26); the exact value and Python are 0 or 1.",
    "R custom cdf outside the table": "Custom table cdf below the first or above the last loss: R returns NA "
                                      "(approxfun without extrapolation); the exact value and Python are 0 or 1.",
    "R custom cdf with repeated losses": "Custom table with a repeated loss (flat part): R approxfun merges the "
                                         "repeated losses (mean of their percentiles), which shifts the cdf on the "
                                         "neighbouring segments too (e.g. 0.15 instead of 0.1); Python equals the "
                                         "exact interpolation. R never evaluates the cdf of a custom table.",
    "R wrong moment (BUG-002)": "R get.var: negative variance (GPD xi >= 1/2, Pareto RT alpha = 1) or NA (alpha = 2); "
                                "Python returns the exact value or inf.",
    "R finite mean that does not exist": "GPD mean for xi > 1: the mean is infinite; R returns a finite (negative) "
                                         "number from the formula, Python returns inf.",
    "R value where none exists (BUG-003)": "R GPD quantile accepts probabilities outside [0, 1] (invalid probability, "
                                           "infeasible return period): R returns a number, the exact answer and "
                                           "Python are NaN.",
    "R variance missing (BUG-004)": "R Negative Binomial export has no Variance (misspelt slot); Python writes it.",
    "UNEXPLAINED": "Difference not covered by the categories above: to investigate.",
}


IMPACTS = {'Identical': 'None.', 'Equal within tolerance': 'None.', 'R rounding': 'None (below 1e-6).', 'R cancellation in a formula': 'None in practice: GPD losses at probabilities below 1e-9 differ by tiny amounts near the threshold; Pareto RT losses above the PML are capped by the simulation (pmin).', 'R GPD cdf outside the support': 'To check in phase 3: R evaluates get.cdf in the Negative Binomial calibration (2-fit_scenarios_negbin.R).', 'R custom cdf outside the table': 'None: R never evaluates the cdf of a custom table.', 'R custom cdf with repeated losses': 'None: R never evaluates the cdf of a custom table.', 'R wrong moment (BUG-002)': 'None in the outputs: only the Lognormal ReMetrica parameters use get.var.', 'R finite mean that does not exist': 'None in the outputs: the GPD mean is not written.', 'R value where none exists (BUG-003)': 'Theoretical losses of the scenario backtest for a GPD LoB whose 100 or 200-year return period is infeasible.', 'R variance missing (BUG-004)': 'Frequency.csv of a Negative Binomial peril has no Variance column.', 'UNEXPLAINED': 'Unknown: to investigate.'}


def to_float(value):
    """R value (hexadecimal float, NA, Inf, -Inf or ERROR) as a float."""
    value = str(value)
    if value in ("NA", "NaN") or value.startswith("ERROR"):
        return math.nan
    if value in ("Inf", "-Inf"):
        return math.inf if value == "Inf" else -math.inf
    return float.fromhex(value)


def close(a, b, value_type):
    if math.isnan(a) and math.isnan(b):
        return True
    if math.isinf(a) or math.isinf(b):
        return a == b
    if math.isnan(a) or math.isnan(b):
        return False
    if value_type == "probability":  # absolute within [-1, 1], relative beyond (inverse pgf of infeasible levels)
        return abs(a - b) <= PROBABILITY_ABS_TOL * max(1.0, abs(b))
    return abs(a - b) <= AMOUNT_REL_TOL * max(abs(b), 1e-300)


def deviation(a, exact, value_type):
    """Absolute deviation (probabilities) or relative deviation (amounts) from the exact value."""
    if math.isnan(a) or math.isnan(exact) or math.isinf(a) or math.isinf(exact):
        return None
    if value_type == "probability":
        return abs(a - exact) / max(1.0, abs(exact))
    return abs(a - exact) / abs(exact) if exact != 0 else abs(a)


def classify(row):
    r, py, ex, vt = row["r_value"], row["python_value"], row["exact_value"], row["value_type"]
    if (math.isnan(r) and math.isnan(py)) or r == py:
        return "Identical"
    if close(py, r, vt):
        return "Equal within tolerance"
    python_exact = close(py, ex, vt)
    function, severity, kind = row["function"], row["severity"], row["kind"]
    if function == "liability:Variance" and math.isnan(r):
        return "R variance missing (BUG-004)"
    if function == "variance" and (math.isnan(r) or r < 0 or math.isinf(py)) and python_exact:
        return "R wrong moment (BUG-002)"
    if function == "mean" and severity.startswith("GPD") and math.isinf(py) and python_exact:
        return "R finite mean that does not exist"
    if math.isnan(py) and math.isnan(ex) and not math.isnan(r) and severity.startswith("GPD"):
        return "R value where none exists (BUG-003)"
    if kind == "severity" and function == "cdf" and python_exact:
        if severity.startswith("GPD") and row["outside_support"]:
            return "R GPD cdf outside the support"
        if severity.startswith("CUS"):
            return "R custom cdf outside the table" if row["outside_support"] else "R custom cdf with repeated losses"
    if python_exact and math.isinf(r) and math.isfinite(ex):
        return "R cancellation in a formula"  # Pareto RT quantile(1): 1 - (1 - (u/T)^alpha) = 0 in R
    if python_exact and not math.isnan(r):
        r_deviation = deviation(r, ex, vt)
        if r_deviation is not None:
            return "R rounding" if r_deviation <= ROUNDING_LIMIT else "R cancellation in a formula"
    return "UNEXPLAINED"


def compare(requests, r_values, severities, frequencies):
    table = requests.merge(r_values, on="id", how="left")
    errors = table[table["value"].astype(str).str.startswith("ERROR")]
    table["r_value"] = table["value"].map(to_float)
    print(f"  Python values ({len(table):,})")
    table["python_value"] = [float(python_value(row, severities, frequencies)) for _, row in table.iterrows()]
    print(f"  exact values, {mp.dps} digits ({len(table):,})")
    exact = [exact_value(row, severities, frequencies) for _, row in table.iterrows()]
    table["exact_value"] = [float(v) for v in exact]
    table["r_minus_python"] = [abs(a - b) if math.isfinite(a) and math.isfinite(b) else None
                               for a, b in zip(table["r_value"], table["python_value"])]
    table["python_deviation"] = [deviation(a, e, vt) for a, e, vt in
                                 zip(table["python_value"], table["exact_value"], table["value_type"])]
    table["r_deviation"] = [deviation(a, e, vt) for a, e, vt in
                            zip(table["r_value"], table["exact_value"], table["value_type"])]
    table["python_vs_exact"] = ["OK" if close(py, ex, vt) else "CHECK"
                                for py, ex, vt in zip(table["python_value"], table["exact_value"], table["value_type"])]
    def outside(row):
        if row["kind"] != "severity" or row["function"] != "cdf":
            return False
        severity, x = severities[row["severity"]], float.fromhex(row["input"])
        return x <= severity.threshold or x >= severity.upper_bound
    table["outside_support"] = table.apply(outside, axis=1)
    table["status"] = table.apply(classify, axis=1)
    return table, errors


# ------------------------------------------------------------------------------------ R runs (PAR-001)

def r_run_rows():
    data = paths.TEST_DATA_DIR
    rows = []
    for case_dir in sorted(converted_test_cases().iterdir()):     # R format, converted for the Python tool
        for peril_dir in find_peril_dirs(case_dir):
            reference = data / "r_reference" / case_dir.name / peril_dir.name
            backtest = pd.read_csv(reference / "scenario_backtest.csv").set_index("LoB")
            fits = pd.read_csv(reference / "severity_fits.csv")
            chosen = fits[fits["chosen"]]
            peril, _ = load_peril(peril_dir)
            peril_freq = peril_frequency(peril.parameters.frequency_mean, peril.parameters.frequency_variance)
            for name, lob in peril.lobs.items():
                if lob.is_custom:
                    severity, law = Custom(lob.custom_percentiles, lob.custom_losses), "Custom"
                else:
                    sel = chosen[chosen["lob"] == name]
                    law = sel["severity_class"].iloc[0]
                    severity = from_r_parameters(law, dict(zip(sel["parameter"], sel["value"])))
                frequency = thin(peril_freq, lob.miss_factor)
                python = oep_loss(frequency, severity, 200, pml=lob.pml) / 1e6
                r_value = float(backtest.loc[name, "Loss_RP_Criterion"])
                rows.append({"case": case_dir.name, "peril": peril_dir.name, "LoB": name, "law": LAW_LABEL[law],
                             "frequency": f"{frequency.distribution} mean {frequency.mean:g}",
                             "miss factor": lob.miss_factor, "PML (M)": lob.pml / 1e6,
                             "R loss RP 200 (M)": r_value, "Python loss RP 200 (M)": python,
                             "relative difference": abs(python - r_value) / abs(r_value),
                             "status": "Equal within tolerance" if abs(python - r_value) <= 1e-12 * abs(r_value)
                             else "UNEXPLAINED"})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------------------------ Excel

HEADER_FILL = PatternFill("solid", fgColor="00008F")
STATUS_FILLS = {
    "Identical": "C6EFCE", "Equal within tolerance": "C6EFCE", "OK": "C6EFCE",
    "UNEXPLAINED": "FFC7CE", "CHECK": "FFC7CE",
}
EXPLAINED_FILL = "FFEB9C"


def law_of(severity_name):
    prefix = severity_name.split(" ")[0]
    return {"LN": "Lognormal", "WB": "Weibull", "GPD": "Generalized Pareto", "RTP": "Pareto RT",
            "CUS": "Custom"}.get(prefix, "")


def detail_frame(table, kind):
    part = table[table["kind"] == kind].copy()
    columns = {"id": "id"}
    if kind != "frequency":
        part["law"] = part["severity"].map(law_of)
        columns.update({"law": "law", "severity": "severity case"})
    if kind != "severity":
        columns["frequency"] = "frequency case"
    columns.update({"function": "function", "input": "input", "r_value": "R", "python_value": "Python",
                    "exact_value": "exact (50 digits)", "r_minus_python": "|R - Python|",
                    "r_deviation": "R deviation from exact", "python_deviation": "Python deviation from exact",
                    "python_vs_exact": "Python vs exact", "status": "status"})
    part = part[list(columns)].rename(columns=columns)
    part["input"] = part["input"].map(lambda v: float.fromhex(v) if v else None)
    return part


def summary_frame(table, r_runs):
    rows = []
    for (kind, law, function), part in table.assign(
            law=table["severity"].map(law_of).where(table["kind"] != "frequency", "Frequency"),
            function_group=table["function"].str.replace(r":.*", ":*", regex=True)
    ).groupby(["kind", "law", "function_group"], sort=False):
        counts = Counter(part["status"])
        equal = part[part["status"].isin(["Identical", "Equal within tolerance"])]
        gaps = [deviation(r, py, vt) for r, py, vt in zip(equal["r_value"], equal["python_value"], equal["value_type"])]
        gaps = [g for g in gaps if g is not None]
        rows.append({
            "scope": {"severity": "Severity", "frequency": "Frequency", "oep": "OEP"}[kind],
            "law": law, "function": function.replace("liability:*", "ReMetrica parameters"),
            "comparisons": len(part),
            "identical": counts["Identical"], "equal within tolerance": counts["Equal within tolerance"],
            "explained differences": len(part) - counts["Identical"] - counts["Equal within tolerance"]
                                     - counts["UNEXPLAINED"],
            "UNEXPLAINED": counts["UNEXPLAINED"],
            "max gap R vs Python (identical and equal rows)": max(gaps) if gaps else None,
            "Python vs exact: CHECK": int((part["python_vs_exact"] == "CHECK").sum()),
        })
    rows.append({"scope": "R runs", "law": "all", "function": "loss at RP 200 (scenario backtest)",
                 "comparisons": len(r_runs), "identical": 0,
                 "equal within tolerance": int((r_runs["status"] == "Equal within tolerance").sum()),
                 "explained differences": 0, "UNEXPLAINED": int((r_runs["status"] == "UNEXPLAINED").sum()),
                 "max gap R vs Python (identical and equal rows)": float(r_runs["relative difference"].max()),
                 "Python vs exact: CHECK": 0})
    return pd.DataFrame(rows)


def write_excel(path, table, r_runs, severities, frequencies, errors, meta):
    summary = summary_frame(table, r_runs)
    status_counts = Counter(table["status"]) + Counter(r_runs["status"])
    categories = pd.DataFrame([{"status": name, "comparisons": status_counts.get(name, 0), "explanation": text,
                                "impact on the R results": IMPACTS[name]} for name, text in CATEGORIES.items()])
    severity_cases = pd.DataFrame([{"severity case": name, "law": LAW_LABEL[R_CLASS[type(s)]],
                                    **({"percentiles": ", ".join(f"{v:g}" for v in s.percentiles),
                                        "losses": ", ".join(f"{v:g}" for v in s.losses)} if isinstance(s, Custom)
                                       else s.parameters()),
                                    "upper bound": s.upper_bound} for name, s in severities.items()])
    frequency_cases = pd.DataFrame([{"frequency case": name, "law": f.distribution, "mean": f.mean,
                                     "variance": f.variance, **f.parameters()} for name, f in frequencies.items()])
    unexplained = int(status_counts.get("UNEXPLAINED", 0))
    python_checks = int((table["python_vs_exact"] == "CHECK").sum())
    verdict = ("All comparisons are identical, equal within tolerance or explained by a documented difference."
               if unexplained == 0 else f"{unexplained} UNEXPLAINED difference(s): to investigate.")
    method = pd.DataFrame({"item": list(meta) + ["Verdict", "Python values not equal to the exact value"],
                           "value": list(meta.values()) + [verdict, python_checks]})

    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        method.to_excel(writer, sheet_name="Summary", index=False, startrow=2)
        summary.to_excel(writer, sheet_name="Summary", index=False, startrow=len(method) + 6)
        categories.to_excel(writer, sheet_name="Status definitions", index=False)
        detail_frame(table, "severity").to_excel(writer, sheet_name="Severity", index=False)
        detail_frame(table, "frequency").to_excel(writer, sheet_name="Frequency", index=False)
        detail_frame(table, "oep").to_excel(writer, sheet_name="OEP", index=False)
        r_runs.to_excel(writer, sheet_name="R runs", index=False)
        severity_cases.to_excel(writer, sheet_name="Severity cases", index=False)
        frequency_cases.to_excel(writer, sheet_name="Frequency cases", index=False)
        if len(errors):
            errors.to_excel(writer, sheet_name="R errors", index=False)
    style_workbook(path, len(method))


def style_workbook(path, method_rows):
    workbook = load_workbook(path)
    for sheet in workbook.worksheets:
        header_rows = [1] if sheet.title != "Summary" else [3, method_rows + 7]
        for header_row in header_rows:
            for cell in sheet[header_row]:
                if cell.value is not None:
                    cell.font = Font(bold=True, color="FFFFFF")
                    cell.fill = HEADER_FILL
                    cell.alignment = Alignment(wrap_text=True, vertical="center")
        for column in range(1, sheet.max_column + 1):
            letter = get_column_letter(column)
            width = max(len(str(sheet.cell(row, column).value or "")) for row in range(1, min(sheet.max_row, 200) + 1))
            sheet.column_dimensions[letter].width = min(max(10, width + 2), 70)
        if sheet.title != "Summary":
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = sheet.dimensions
        headers = {cell.value: cell.column for cell in sheet[header_rows[-1]] if cell.value}
        for name in ("status", "Python vs exact"):
            if name in headers:
                for row in range(header_rows[-1] + 1, sheet.max_row + 1):
                    cell = sheet.cell(row, headers[name])
                    color = STATUS_FILLS.get(cell.value, EXPLAINED_FILL if cell.value else None)
                    if color:
                        cell.fill = PatternFill("solid", fgColor=color)
        for name in ("UNEXPLAINED", "Python vs exact: CHECK"):
            if name in headers:
                for row in range(header_rows[-1] + 1, sheet.max_row + 1):
                    cell = sheet.cell(row, headers[name])
                    cell.fill = PatternFill("solid", fgColor="C6EFCE" if not cell.value else "FFC7CE")
    summary = workbook["Summary"]
    summary["A1"] = "Distributions: R tool vs Python migration"
    summary["A1"].font = Font(bold=True, size=14, color="00008F")
    summary.column_dimensions["B"].width = 70
    order = ["Summary", "Status definitions", "Severity", "Frequency", "OEP", "R runs", "Severity cases",
             "Frequency cases", "R errors"]
    workbook._sheets.sort(key=lambda sheet: order.index(sheet.title) if sheet.title in order else len(order))
    summary.cell(row=method_rows + 6, column=1,
                 value="Gap: relative difference for amounts, absolute difference for probabilities "
                       "(relative beyond [-1, 1]).").font = Font(italic=True)
    workbook.save(path)


# ------------------------------------------------------------------------------------ main

def run_comparison(r_functions=DEFAULT_R_FUNCTIONS, output=DEFAULT_OUTPUT):
    """Run the whole comparison. Returns (Excel report path, {status: count}, number of Python CHECK rows)."""
    started = datetime.now()
    work = Path(output) / f"distributions_{started:%Y%m%d_%H%M%S}"
    work.mkdir(parents=True, exist_ok=True)

    severities, frequencies = severity_grid(), frequency_grid()
    requests = build_requests(severities, frequencies)
    print(f"{len(severities)} severity cases, {len(frequencies)} frequency cases, {len(requests):,} comparisons")

    # inputs for R
    pd.DataFrame([{"case": name, "r_class": R_CLASS[type(s)],
                   **({} if isinstance(s, Custom) else {k: float(v).hex() for k, v in s.parameters().items()}),
                   "table": name if isinstance(s, Custom) else ""}
                  for name, s in severities.items()]).to_csv(work / "severity_cases.csv", index=False)
    pd.DataFrame([{"table": name, "percentile": float(p).hex(), "loss": float(x).hex()}
                  for name, s in severities.items() if isinstance(s, Custom)
                  for p, x in zip(s.percentiles, s.losses)]).to_csv(work / "custom_tables.csv", index=False)
    pd.DataFrame([{"case": name, "r_class": "Poisson" if f.distribution == POISSON else "NegBin",
                   "mean": float(f.mean).hex(),
                   "r": "" if f.distribution == POISSON else float(f.r).hex(),
                   "p": "" if f.distribution == POISSON else float(f.p).hex()}
                  for name, f in frequencies.items()]).to_csv(work / "frequency_cases.csv", index=False)
    requests.drop(columns="value_type").to_csv(work / "requests.csv", index=False)

    print("Running R ...")
    r_version = subprocess.run(["Rscript", "--version"], capture_output=True, text=True).stderr.strip() or \
        subprocess.run(["Rscript", "--version"], capture_output=True, text=True).stdout.strip()
    subprocess.run(["Rscript", str(paths.PARITY_DIR / "r_eval_distributions.R"), str(r_functions), str(work)],
                   check=True)
    r_values = pd.read_csv(work / "r_values.csv", dtype={"value": str}, keep_default_na=False)

    print("Comparing ...")
    table, errors = compare(requests, r_values, severities, frequencies)
    r_runs = r_run_rows()
    meta = {
        "Date": f"{started:%Y-%m-%d %H:%M}",
        "Python tool": f"multiline {__version__} (multiline.severity.laws, multiline.frequency.laws, multiline.severity.oep)",
        "R tool": f"{os.path.relpath(Path(r_functions) / '0-DistributionS4.R', REPO_DIR)}, {os.path.relpath(Path(r_functions) / '1-generalfunctions.R', REPO_DIR)}",
        "R version": r_version,
        "Python version": f"{platform.python_version()}, numpy {np.__version__}, mpmath {mpmath.__version__}",
        "Exact reference": f"same formulas evaluated with {mp.dps} significant digits (mpmath) from the same "
                           "double-precision inputs",
        "Tolerances": f"amounts: relative {AMOUNT_REL_TOL:g}; probabilities: absolute {PROBABILITY_ABS_TOL:g} "
                      "(relative beyond [-1, 1]: inverse generating function below P(N = 0))",
        "Severity cases": f"{len(severities)} (Lognormal, Weibull, GPD, Pareto RT, custom tables): sheet "
                          "Severity cases",
        "Frequency cases": f"{len(frequencies)} (Poisson, Negative Binomial): sheet Frequency cases",
        "Comparisons": f"{len(table):,} on the grid + {len(r_runs)} LoBs of the R test runs",
        "Regenerate": "python3 validation/parity/compare_distributions_with_r.py",
    }
    path = work / "distributions_r_vs_python.xlsx"
    write_excel(path, table, r_runs, severities, frequencies, errors, meta)
    counts = Counter(table["status"]) + Counter(r_runs["status"])
    print("\nStatus counts:")
    for name in CATEGORIES:
        if counts.get(name):
            print(f"  {name:<40} {counts[name]:>8,}")
    print(f"  Python vs exact: CHECK                   {(table['python_vs_exact'] == 'CHECK').sum():>8,}")
    print(f"  R errors                                 {len(errors):>8,}")
    print(f"\nExcel report: {path}")
    print(f"Duration: {(datetime.now() - started).total_seconds():.0f} s")
    return path, dict(counts), int((table["python_vs_exact"] == "CHECK").sum())


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--r-functions", type=Path, default=DEFAULT_R_FUNCTIONS,
                        help="folder of the R tool holding 0-DistributionS4.R and 1-generalfunctions.R")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    _, counts, python_checks = run_comparison(args.r_functions, args.output)
    return 1 if counts.get("UNEXPLAINED") or python_checks else 0


if __name__ == "__main__":
    sys.exit(main())
