"""Frequency model: number of events per year above the thresholds.

Technical documentation (P_GMS_S6_M_F_CAT_Man_Made_Modelling), frequency section:
  * Poisson when mean >= variance (the variance is then ignored), otherwise Negative
    Binomial calibrated by the method of moments: p = mean / variance,
    r = mean * p / (1 - p), so that P(N = k) = C(k + r - 1, k) p^r (1 - p)^k.
  * Per LoB, each event hits the LoB with probability 1 - miss factor (independent
    thinning). The thinned count stays Poisson / Negative Binomial with
      Poisson : lambda_LoB = (1 - mf) * lambda
      NegBin  : mean_LoB = (1 - mf) * mean,
                variance_LoB = (1 - mf) * (variance - (variance - mean) * mf)
"""

import math
from dataclasses import dataclass

import numpy as np

POISSON = "Poisson"
NEGATIVE_BINOMIAL = "Negative Binomial"


@dataclass(frozen=True)
class FrequencyModel:
    """Annual number of events: Poisson or Negative Binomial, with its mean and variance."""
    distribution: str
    mean: float
    variance: float

    @property
    def p(self):
        """Negative Binomial probability parameter (R dnbinom 'prob')."""
        return self.mean / self.variance

    @property
    def r(self):
        """Negative Binomial size parameter (R dnbinom 'size')."""
        p = self.p
        return self.mean * p / (1.0 - p)

    def probability_of_no_event(self):
        if self.distribution == POISSON:
            return math.exp(-self.mean)
        return self.p ** self.r

    def probability_of_at_least_one_event(self):
        return 1.0 - self.probability_of_no_event()

    def pgf(self, t):
        """Probability generating function E[t^N], vectorised (R get.fmgf).

        With F the severity cdf, pgf(F(x)) = P(no event above x in the year), so the
        annual exceedance probability of x (OEP) is 1 - pgf(F(x)).
        """
        t = np.asarray(t, dtype=float)
        if self.distribution == POISSON:
            result = np.exp(self.mean * (t - 1.0))
        else:
            result = (self.p / (1.0 - (1.0 - self.p) * t)) ** self.r
        return float(result) if result.ndim == 0 else result

    def inverse_pgf(self, y):
        """t such that pgf(t) = y, vectorised (R get.Inv.fmgf).

        Defined for y in [P(N = 0), 1]; a smaller y (return period below the smallest
        feasible one) gives a negative t, i.e. no severity quantile.
        """
        y = np.asarray(y, dtype=float)
        with np.errstate(divide="ignore", invalid="ignore"):
            if self.distribution == POISSON:
                result = 1.0 + np.log(y) / self.mean
            else:
                root = y ** (1.0 / self.r)
                result = (root - self.p) / ((1.0 - self.p) * root)
        return float(result) if result.ndim == 0 else result

    def parameters(self):
        """Parameters with the R slot names."""
        if self.distribution == POISSON:
            return {"mean": self.mean}
        return {"r": self.r, "p": self.p}

    def remetrica_parameters(self):
        """Parameters of the R "liability" export (Frequency.csv).

        R wrote no Variance for the Negative Binomial (get.var read a misspelt slot);
        it is written here.
        """
        if self.distribution == POISSON:
            return {"Mean": self.mean}
        return {"Mean": self.mean, "Variance": self.variance, "Param.NB.r": self.r, "Param.NB.p": self.p}


def peril_frequency(mean, variance):
    """Frequency model of the peril from the annual mean and variance of the inputs."""
    if mean >= variance:
        return FrequencyModel(POISSON, mean, mean)
    return FrequencyModel(NEGATIVE_BINOMIAL, mean, variance)


def thin(model, miss_factor):
    """Frequency of the events that hit a LoB with the given miss factor."""
    hit = 1.0 - miss_factor
    if model.distribution == POISSON:
        return FrequencyModel(POISSON, hit * model.mean, hit * model.mean)
    variance = hit * (model.variance - (model.variance - model.mean) * miss_factor)
    return FrequencyModel(NEGATIVE_BINOMIAL, hit * model.mean, variance)


def minimum_return_period(model):
    """Smallest return period a LoB scenario can have (OEP of the smallest loss).

    A loss at return period RP has an annual exceedance probability 1/RP, which can
    never exceed the probability of having at least one event in the year.
    """
    probability = model.probability_of_at_least_one_event()
    return math.inf if probability <= 0 else 1.0 / probability
