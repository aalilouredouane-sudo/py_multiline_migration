# Bugs of the R tool found during the migration

Each bug is reproduced from the frozen R reference (`tests/data/r_reference/`) and its
fix is covered by a `BUG-xxx` non-regression test (see
[test_catalogue.md](test_catalogue.md)). "Impact" describes the effect on the R results.

| Test | R source | Bug | Impact on R results | Python |
|---|---|---|---|---|
| BUG-001 | `1-datatreatment.R`, `2-fit_scenarios.R` | The LoBs are reordered by the correlation matrix, but `Distributions_LoB.csv` is then read by row position (`distrib_Lob[j, ]`) | **Severe**: when the two files list the LoBs in different orders, each LoB is fitted with another LoB's law (STEC −29 % on the test case) | every input is keyed by LoB name |
| BUG-002 | `0-DistributionS4.R`, `get.var` | Variance of the GPD for ξ ≥ 1/2 (finite, negative), of the Pareto RT for α = 1 (E[X] used in place of E[X²]: negative) and α = 2 (division by zero: NA) | none found in the outputs: only the Lognormal ReMetrica parameters use `get.var`; latent for any future use | inf for the GPD; exact closed forms for the Pareto RT |
| BUG-003 | `0-DistributionS4.R`, `get.quantile(GPareto)` | Negative probabilities accepted: a return period below the smallest feasible one gives a loss below the threshold (even negative) instead of NA | theoretical backtest losses of a GPD LoB whose frequency is below 1 / 200 per year | NaN, like the other laws |
| BUG-004 | `0-DistributionS4.R`, `get.var(NegBin)` | Reads the misspelt slot `sr`: the variance is empty | the `Variance` column is missing from the Negative Binomial `Frequency.csv` | `Variance` written |

## Other defects

Found while porting and by the large comparison of
`tools/compare_distributions_with_r.py` (58,000 comparisons, Excel report in
`../o_py_multiline_migration/parity/`). Corrected in Python; no effect on the R results
found so far, unless stated.

| R source | Defect | Effect on the R results | Python |
|---|---|---|---|
| `get.cdf(GPareto)` | Formula evaluated outside its domain: values outside [0, 1] below the threshold (e.g. −1) and beyond the upper bound when ξ < 0 (up to 3e26), or NaN | **to check in phase 3**: `get.cdf` is used by the Negative Binomial calibration (`2-fit_scenarios_negbin.R`) | clipped to [0, 1] (DST-005) |
| `get.mean(GPareto)` | Finite (negative) mean for ξ > 1, where the mean is infinite | none: the GPD mean is not written | inf (DST-004) |
| `get.quantile(RTPareto)` | `1 - p (1 - (u/T)^α)` cancels near p = 1: quantile above the PML, Inf at p = 1 when (u/T)^α < 1e-16 | none: the simulation caps the losses at the PML | accurate formula (DST-001, DST-005) |
| `get.quantile(GPareto)` | `((1 - p)^-ξ - 1) / ξ` cancels for ξ close to 0 at very small p (up to 11 % relative on losses ~1e-12 σ above the threshold); `log(1 - p)` without `log1p` | none in practice | `expm1` / `log1p` (DST-001) |
| `get.cdf(Custom)` | NA below the first and above the last loss; with a repeated loss, `approxfun` merges the repeated points, which shifts the cdf on the neighbouring segments too (0.15 instead of 0.1) | none: the cdf of a custom table is never evaluated | exact interpolation (DST-005, DST-007) |
| `get.mean(Custom)`, `get.var(Custom)` | Upper Riemann sum of the table, not the moments of the interpolated law | none: not used | exact moments (DST-004, DST-007) |
| `get.parameter(lnorm, "liability")` | `M_RM = mean - threshold` cancels for a large threshold (relative error up to 7e-10) | negligible | computed directly (comparison tool) |
| `get.quantile(Poisson)` S4 method | Refers to an undefined variable `lambda` | none: not used | not ported |
