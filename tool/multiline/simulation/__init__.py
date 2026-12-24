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

Modules: random_streams (random numbers at fixed addresses, number of events per year),
copula (factor of the correlation matrix), losses (event losses, annual AEP / OEP, curves),
backtest (scenario backtest of the simulation).
"""
