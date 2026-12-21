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
| BUG-005 | `2-fit_scenarios_negbin.R`, `fit.scenariosOEP.BinNeg.GPareto` | The Nelder-Mead start of the GPD fallback is `c(-0.5, Amount / 10)`: 3 values (both scenario amounts) for a 2-parameter law, so the search runs in 3 dimensions | none on feasible scenarios: the fallback is only reached when the scenarios cannot be reproduced (RP1 below the smallest feasible return period), which Python rejects before any fit (CHK-FEASIBILITY) | 2-value start `(log ξ, σ)`, like the Poisson GPD fallback |
| BUG-006 | `PS6_multiline_main_eframe_Local.R`, `2-fit_custom.R` | The loop over the custom LoBs runs over the number of all LoBs (`lob_names_custom[LoB_step2]` read beyond the custom list) | **the R run fails** for a peril mixing scenario LoBs and custom LoBs | every LoB handled by name |

## Other defects

Found while porting and by the large comparison of
`tools/compare_distributions_with_r.py` (58,000 comparisons, Excel report in
`../o_py_multiline_migration/parity/`). Corrected in Python; no effect on the R results
found so far, unless stated.

| R source | Defect | Effect on the R results | Python |
|---|---|---|---|
| `get.cdf(GPareto)` | Formula evaluated outside its domain: values outside [0, 1] below the threshold (e.g. −1) and beyond the upper bound when ξ < 0 (up to 3e26), or NaN | none (checked in phase 3): the Negative Binomial calibration evaluates it only in the Nelder-Mead fallback, reached only by infeasible scenarios, which Python rejects (calibration comparison: 0 unexplained difference) | clipped to [0, 1] (DST-005); the calibration port keeps R's formula (CAL-003) |
| `get.mean(GPareto)` | Finite (negative) mean for ξ > 1, where the mean is infinite | none: the GPD mean is not written | inf (DST-004) |
| `get.quantile(RTPareto)` | `1 - p (1 - (u/T)^α)` cancels near p = 1: quantile above the PML, Inf at p = 1 when (u/T)^α < 1e-16 | none: the simulation caps the losses at the PML | accurate formula (DST-001, DST-005) |
| `get.quantile(GPareto)` | `((1 - p)^-ξ - 1) / ξ` cancels for ξ close to 0 at very small p (up to 11 % relative on losses ~1e-12 σ above the threshold); `log(1 - p)` without `log1p` | none in practice | `expm1` / `log1p` (DST-001) |
| `get.cdf(Custom)` | NA below the first and above the last loss; with a repeated loss, `approxfun` merges the repeated points, which shifts the cdf on the neighbouring segments too (0.15 instead of 0.1) | none: the cdf of a custom table is never evaluated | exact interpolation (DST-005, DST-007) |
| `get.mean(Custom)`, `get.var(Custom)` | Upper Riemann sum of the table, not the moments of the interpolated law | none: not used | exact moments (DST-004, DST-007) |
| `get.parameter(lnorm, "liability")` | `M_RM = mean - threshold` cancels for a large threshold (relative error up to 7e-10) | negligible | computed directly (comparison tool) |
| `get.quantile(Poisson)` S4 method | Refers to an undefined variable `lambda` | none: not used | not ported |

## Other defects of the calibration

Found while porting `2-fit_scenarios_poisson.R`, `2-fit_scenarios_negbin.R` and
`2-fit_custom.R`, and by the large comparison of `tools/compare_calibration_with_r.py`
(28,800 fits, 0 unexplained difference, Excel report in `../o_py_multiline_migration/parity/`).

| R source | Defect | Effect on the R results | Python |
|---|---|---|---|
| `2-fit_scenarios.R` (choice of the law) | A failed fit of the chosen law stops the whole run with an R error, without saying which LoB or why | the run fails | blocking error CAL-FIT-FAILED naming the LoB, the reason and the laws that can be fitted; the other perils run (CAL-006, CAL-007) |
| `fit.scenariosOEP.*` | Parameters that define no law (e.g. σ ≤ 0, ξ = NaN), or laws with an infinite error whose losses are far from the scenarios, are kept | invalid severities if such a law is chosen (only on infeasible or degenerate scenarios in the comparison grid) | fit reported as failed (CAL-006) |
| `error_function` (fitting error) | The error compares return periods computed through the cdf; for a GPD ending just above Loss2 (very negative ξ, RP1 close to the smallest feasible return period) the cdf at Loss2 is ill-conditioned: errors of 1e3 to Inf for laws that do go through both scenarios (losses within 1e-15) | misleading `fitting_errors.csv`; the law itself is right | error kept for display; the scenarios are judged on the OEP losses at RP1 and RP2 (CAL-010) |
| `fit.scenariosOEP.*.RTPareto` | With Loss2 = PML, Loss2 has no finite return period: Poisson fails, the Negative Binomial returns rounding noise (Σ pmf = 1 or 1 − ulp) | arbitrary α when such a LoB chooses the Pareto RT | fit reported as failed with the reason (CAL-007) |
| `fit.scenariosOEP.*` | No message when the chosen law misses the scenarios (Pareto RT: fitting errors up to 2,278 in the R test runs) | silent | warning CAL-SCENARIO-GAP with the fitted losses and the laws that reproduce both scenarios (CAL-008) |
| `fit.scenariosOEP.*.GPareto` | No message when the fitted GPD is bounded below the PML (ξ < 0) | silent: e.g. Liability_General of the R test runs ends at 23.7 M for a PML of 100 M | warning CAL-BOUNDED-LAW (CAL-010) |
| `PS6_multiline_main_eframe_Local.R` | `set.seed` called inside the custom LoB loop | to check with the simulation (phase 4) | single seed for the run |
| `2-fit_scenarios_poisson.R`, `2-fit_custom.R` | Dead code: `LPoisson.*`, `FPoisson.Custom`, `BinNeg.Custom` | none | not ported |

The 5 % gap between the R simulated loss of Liability_General at RP 50 (2.849 M) and its
scenario (3 M) is not a calibration defect: the fitted law gives 3 M at RP 50 exactly
(PAR-002). 2.849 M is the loss at RP 49.3, a 1.3 % difference in probability (Monte Carlo
noise) amplified by a steep OEP (elasticity about 4.5 near the smallest feasible return
period 40.5). To check again with the simulation (phase 4).
