"""Severity distributions of the LoBs (loss amount of one event above the threshold).

Each law is a frozen dataclass with vectorised functions (numpy arrays in, numpy arrays
out; a scalar input gives a float):

    cdf(x)        P(X <= x): 0 below the threshold, 1 from the upper bound of the support
    survival(x)   P(X > x)
    quantile(p)   inverse cdf; NaN for p outside [0, 1]
    mean(), variance()   inf when the moment does not exist
    upper_bound   largest possible loss (inf for unbounded laws)
    parameters()            parameters with the R slot names (threshold, meanlog, ...)
    remetrica_parameters()  parameters in the ReMetrica convention of the R "liability"
                            export (Severity_<LoB>.csv)

Laws (R source: 02_functions/0-DistributionS4.R):

    Lognormal            X = u + exp(N(meanlog, sdlog^2))
    Weibull              P(X > u + y) = exp(-(y / scale)^shape)
    GeneralizedPareto    P(X > u + y) = (1 + xi y / sigma)^(-1 / xi)   (exp(-y / sigma) if xi = 0)
    ParetoRightTruncated P(X > x) = ((u / x)^alpha - (u / T)^alpha) / (1 - (u / T)^alpha), u <= x <= T
    Custom               quantile = linear interpolation of a percentile table

Differences with R, all on cases R got wrong or left undefined (tests DST-0xx):
    * GPD cdf is clipped to [0, 1] (R returned NaN beyond the upper bound when xi < 0 and
      negative values below the threshold).
    * GPD mean (xi >= 1) and variance (xi >= 1/2) are inf (R returned finite, sometimes
      negative numbers).
    * Pareto RT variance for alpha = 1 (R used E[X] in place of E[X^2]) and alpha = 2 (R
      divided by zero).
    * Custom mean and variance are the exact moments of the interpolated table (R used an
      upper Riemann sum; it was not used in the outputs). Custom cdf is 0 below the first
      loss and 1 above the last (R returned NA).
"""

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.special import ndtr, ndtri

from multiline.common.model import SeverityLaw


def _as_array(values):
    """(float array of at least one dimension, True if the input was a scalar)."""
    array = np.asarray(values, dtype=float)
    return np.atleast_1d(array).copy(), array.ndim == 0


def _result(array, scalar):
    return float(array[0]) if scalar else array


def _probabilities(p):
    """p as a float array with NaN outside [0, 1]."""
    array, scalar = _as_array(p)
    array[~((array >= 0.0) & (array <= 1.0))] = np.nan
    return array, scalar


def _require(condition, message):
    if not condition:
        raise ValueError(message)


class SeverityDistribution:
    """Common interface; subclasses implement _cdf (for x > threshold) and _quantile."""

    law = None
    remetrica_name = None

    @property
    def upper_bound(self):
        return math.inf

    def cdf(self, x):
        array, scalar = _as_array(x)
        result = np.zeros_like(array)
        above = array > self.threshold
        with np.errstate(all="ignore"):
            result[above] = self._cdf(array[above])
        result[array >= self.upper_bound] = 1.0
        result[np.isnan(array)] = np.nan
        return _result(np.clip(result, 0.0, 1.0), scalar)

    def survival(self, x):
        return 1.0 - self.cdf(x)

    def quantile(self, p):
        array, scalar = _probabilities(p)
        with np.errstate(all="ignore"):
            result = self._quantile(array)
        return _result(result, scalar)

    def parameters(self):
        raise NotImplementedError

    def remetrica_parameters(self):
        raise NotImplementedError


@dataclass(frozen=True)
class Lognormal(SeverityDistribution):
    threshold: float
    meanlog: float
    sdlog: float

    law = SeverityLaw.LOGNORMAL
    remetrica_name = "LogNormal"

    def __post_init__(self):
        _require(self.sdlog > 0, f"Lognormal: sdlog must be > 0 (got {self.sdlog})")

    def _cdf(self, x):
        return ndtr((np.log(x - self.threshold) - self.meanlog) / self.sdlog)

    def survival(self, x):
        # upper tail computed directly: no cancellation in 1 - cdf for large losses
        array, scalar = _as_array(x)
        result = np.ones_like(array)
        above = array > self.threshold
        with np.errstate(all="ignore"):
            result[above] = ndtr(-(np.log(array[above] - self.threshold) - self.meanlog) / self.sdlog)
        result[np.isnan(array)] = np.nan
        return _result(result, scalar)

    def _quantile(self, p):
        return self.threshold + np.exp(self.meanlog + self.sdlog * ndtri(p))

    def mean(self):
        return self.threshold + math.exp(self.meanlog + self.sdlog ** 2 / 2)

    def variance(self):
        return math.expm1(self.sdlog ** 2) * math.exp(2 * self.meanlog + self.sdlog ** 2)

    def parameters(self):
        return {"threshold": self.threshold, "meanlog": self.meanlog, "sdlog": self.sdlog}

    def remetrica_parameters(self):
        # mean above the threshold, computed directly (R's mean - threshold cancels for a large threshold)
        return {"M_RM": math.exp(self.meanlog + self.sdlog ** 2 / 2), "SD_RM": math.sqrt(self.variance()),
                "Position_RM": self.threshold}


@dataclass(frozen=True)
class Weibull(SeverityDistribution):
    threshold: float
    shape: float
    scale: float

    law = SeverityLaw.WEIBULL
    remetrica_name = "Weibull"

    def __post_init__(self):
        _require(self.shape > 0 and self.scale > 0,
                 f"Weibull: shape and scale must be > 0 (got {self.shape}, {self.scale})")

    def _cdf(self, x):
        return -np.expm1(-((x - self.threshold) / self.scale) ** self.shape)

    def _quantile(self, p):
        return self.threshold + self.scale * (-np.log1p(-p)) ** (1.0 / self.shape)

    def mean(self):
        return self.threshold + self.scale * math.gamma(1 + 1 / self.shape)

    def variance(self):
        return self.scale ** 2 * (math.gamma(1 + 2 / self.shape) - math.gamma(1 + 1 / self.shape) ** 2)

    def parameters(self):
        return {"threshold": self.threshold, "shape": self.shape, "scale": self.scale}

    def remetrica_parameters(self):
        # ReMetrica Weibull: P(X > u + y) = exp(-Scale_RM * y^shape)
        return {"Scale_RM": self.scale ** (-self.shape), "Shape_RM": self.shape, "Position_RM": self.threshold}


@dataclass(frozen=True)
class GeneralizedPareto(SeverityDistribution):
    threshold: float
    xi: float       # shape (R slot "ksi")
    sigma: float    # scale

    law = SeverityLaw.GPD
    remetrica_name = "Generalized Pareto"

    def __post_init__(self):
        _require(self.sigma > 0, f"Generalized Pareto: sigma must be > 0 (got {self.sigma})")

    @property
    def upper_bound(self):
        return self.threshold - self.sigma / self.xi if self.xi < 0 else math.inf

    def _cdf(self, x):
        z = (x - self.threshold) / self.sigma
        if self.xi == 0:
            return -np.expm1(-z)
        return -np.expm1(-np.log1p(self.xi * z) / self.xi)

    def _quantile(self, p):
        log_survival = np.log1p(-p)
        if self.xi == 0:
            return self.threshold - self.sigma * log_survival
        return self.threshold + self.sigma * np.expm1(-self.xi * log_survival) / self.xi

    def mean(self):
        return self.threshold + self.sigma / (1 - self.xi) if self.xi < 1 else math.inf

    def variance(self):
        if self.xi >= 0.5:
            return math.inf
        return self.sigma ** 2 / ((1 - self.xi) ** 2 * (1 - 2 * self.xi))

    def parameters(self):
        return {"threshold": self.threshold, "ksi": self.xi, "sigma": self.sigma}

    def remetrica_parameters(self):
        return {"Scale_RM": self.sigma, "Shape_RM": self.xi, "Position_RM": self.threshold}


@dataclass(frozen=True)
class ParetoRightTruncated(SeverityDistribution):
    threshold: float
    pml: float
    alpha: float

    law = SeverityLaw.PARETO_RT
    remetrica_name = "Truncated Pareto"

    def __post_init__(self):
        _require(self.threshold > 0, f"Pareto RT: threshold must be > 0 (got {self.threshold})")
        _require(self.pml > self.threshold, f"Pareto RT: PML must be above the threshold (got {self.pml})")
        _require(self.alpha > 0, f"Pareto RT: alpha must be > 0 (got {self.alpha})")

    @property
    def upper_bound(self):
        return self.pml

    @property
    def _truncation(self):
        """1 - (u / T)^alpha: probability mass of the untruncated Pareto below the PML."""
        return -math.expm1(self.alpha * math.log(self.threshold / self.pml))

    def _cdf(self, x):
        return -np.expm1(self.alpha * np.log(self.threshold / x)) / self._truncation

    def _quantile(self, p):
        # 1 - p (1 - (u/T)^alpha) written without cancellation near p = 1
        remaining = (1.0 - p) + p * (self.threshold / self.pml) ** self.alpha
        return self.threshold * remaining ** (-1.0 / self.alpha)

    def _raw_moment(self, k):
        """E[X^k] (k = 1, 2), including the logarithmic cases alpha = k."""
        u, t, a = self.threshold, self.pml, self.alpha
        scale = a * u ** a / self._truncation
        if math.isclose(a, k, rel_tol=0, abs_tol=1e-12):
            return scale * math.log(t / u)
        return scale * (t ** (k - a) - u ** (k - a)) / (k - a)

    def mean(self):
        return self._raw_moment(1)

    def variance(self):
        return self._raw_moment(2) - self._raw_moment(1) ** 2

    def parameters(self):
        return {"threshold": self.threshold, "PML": self.pml, "alpha": self.alpha}

    def remetrica_parameters(self):
        return {"Alpha_RM": self.alpha, "Maximum_RM": self.pml, "Minimum_RM": self.threshold}


@dataclass(frozen=True, eq=False)
class Custom(SeverityDistribution):
    """Percentile table: quantile(p) interpolates linearly between the given points."""

    percentiles: np.ndarray
    losses: np.ndarray
    threshold: float = field(init=False)

    law = SeverityLaw.CUSTOM
    remetrica_name = "Custom Distribution"

    def __post_init__(self):
        percentiles = np.asarray(self.percentiles, dtype=float).copy()
        losses = np.asarray(self.losses, dtype=float).copy()
        _require(percentiles.ndim == 1 and percentiles.shape == losses.shape and len(percentiles) >= 2,
                 "Custom: percentiles and losses must be two vectors of the same length (>= 2)")
        _require(bool(np.all(np.diff(percentiles) > 0)), "Custom: percentiles must be increasing")
        _require(bool(np.all(np.diff(losses) >= 0)), "Custom: losses must not decrease")
        _require(percentiles[0] >= 0 and percentiles[-1] <= 1, "Custom: percentiles must be within [0, 1]")
        percentiles.flags.writeable = False
        losses.flags.writeable = False
        object.__setattr__(self, "percentiles", percentiles)
        object.__setattr__(self, "losses", losses)
        # losses below the first tabulated loss have probability percentiles[0] (0 in valid inputs)
        object.__setattr__(self, "threshold", float(losses[0]))

    @property
    def upper_bound(self):
        return float(self.losses[-1])

    def cdf(self, x):
        """Largest p with quantile(p) <= x (right-continuous, also on flat parts of the table)."""
        array, scalar = _as_array(x)
        index = np.searchsorted(self.losses, array, side="right")
        inside = (index > 0) & (index < len(self.losses))
        result = np.where(index == 0, 0.0, 1.0).astype(float)
        i = index[inside]
        low, high = self.losses[i - 1], self.losses[i]
        weight = (array[inside] - low) / (high - low)
        result[inside] = self.percentiles[i - 1] + weight * (self.percentiles[i] - self.percentiles[i - 1])
        result[np.isnan(array)] = np.nan
        return _result(result, scalar)

    def quantile(self, p):
        array, scalar = _probabilities(p)
        outside = (array < self.percentiles[0]) | (array > self.percentiles[-1])
        result = np.interp(array, self.percentiles, self.losses)
        result[outside | np.isnan(array)] = np.nan
        return _result(result, scalar)

    def _segments(self):
        return np.diff(self.percentiles), self.losses[:-1], self.losses[1:]

    def mean(self):
        width, low, high = self._segments()
        return float(np.sum(width * (low + high) / 2) / np.sum(width))

    def variance(self):
        width, low, high = self._segments()
        second = np.sum(width * (low ** 2 + low * high + high ** 2) / 3) / np.sum(width)
        return float(second - self.mean() ** 2)

    def parameters(self):
        return {"Percentile": self.percentiles.tolist(), "Loss": self.losses.tolist()}

    def remetrica_parameters(self):
        return {"Percentile": self.percentiles.tolist(), "Loss": self.losses.tolist()}


LAWS = {
    SeverityLaw.LOGNORMAL: Lognormal,
    SeverityLaw.WEIBULL: Weibull,
    SeverityLaw.GPD: GeneralizedPareto,
    SeverityLaw.PARETO_RT: ParetoRightTruncated,
    SeverityLaw.CUSTOM: Custom,
}

# R S4 class name -> law (R reference files, RData dumps)
R_CLASS_NAMES = {
    "lnorm": SeverityLaw.LOGNORMAL,
    "Weibull": SeverityLaw.WEIBULL,
    "GPareto": SeverityLaw.GPD,
    "RTPareto": SeverityLaw.PARETO_RT,
    "Custom": SeverityLaw.CUSTOM,
}


def from_r_parameters(r_class, parameters):
    """Build a severity from an R class name and its slot values (e.g. {"ksi": .., "sigma": ..})."""
    law = R_CLASS_NAMES[r_class]
    p = parameters
    if law is SeverityLaw.LOGNORMAL:
        return Lognormal(p["threshold"], p["meanlog"], p["sdlog"])
    if law is SeverityLaw.WEIBULL:
        return Weibull(p["threshold"], p["shape"], p["scale"])
    if law is SeverityLaw.GPD:
        return GeneralizedPareto(p["threshold"], p["ksi"], p["sigma"])
    if law is SeverityLaw.PARETO_RT:
        return ParetoRightTruncated(p["threshold"], p["PML"], p["alpha"])
    return Custom(p["Percentile"], p["Loss"])
