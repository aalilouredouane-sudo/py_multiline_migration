"""Occurrence exceedance (OEP) curve of a LoB: largest event loss of the year.

With N the number of events of the year (frequency) and F the cdf of one event loss
(severity), the largest loss of the year M satisfies P(M <= x) = pgf(F(x)). Hence:

    return period of a loss x   RP(x) = 1 / (1 - pgf(F(x)))
    loss at a return period RP  x(RP) = F^-1(pgf^-1(1 - 1 / RP))

R sources: OEP_builder (1-generalfunctions.R), get.OEP.fct / get.RP.fct
(0-DistributionS4.R), theoretical losses of the scenario backtest
(3-random_loss_generator.R, capped by the PML).
"""

import numpy as np


def oep_loss(frequency, severity, return_periods, pml=None):
    """Loss at the given return periods, capped by the PML when given.

    NaN for a return period below the smallest feasible one (1 / P(N >= 1)).
    """
    return_periods = np.asarray(return_periods, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        probability = frequency.inverse_pgf(1.0 - 1.0 / return_periods)
    loss = np.asarray(severity.quantile(probability), dtype=float)
    if pml is not None:
        loss = np.where(np.isnan(loss), np.nan, np.minimum(loss, pml))
    return float(loss) if loss.ndim == 0 else loss


def oep_return_period(frequency, severity, losses, pml=None):
    """Return period of the given losses (inf at and above the PML when given)."""
    losses = np.asarray(losses, dtype=float)
    no_exceedance = np.asarray(frequency.pgf(severity.cdf(losses)), dtype=float)
    with np.errstate(divide="ignore"):
        result = 1.0 / (1.0 - no_exceedance)
    if pml is not None:
        result = np.where(losses >= pml, np.inf, result)
    return float(result) if result.ndim == 0 else result
