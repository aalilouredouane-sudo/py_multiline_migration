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

POISSON = "Poisson"
NEGATIVE_BINOMIAL = "Negative Binomial"


@dataclass(frozen=True)
class FrequencyModel:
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
