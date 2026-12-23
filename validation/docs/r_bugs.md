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
| BUG-007 | `PS6_multiline_main_eframe_Local.R`, `3-random_loss_generator.R` | `set.seed(Target.year)` before simulating every peril: all the perils of a year draw the same random numbers. Each peril has its own frequency, but two perils with the same frequency law (e.g. both Poisson, whatever their means) draw their numbers of events from the same uniforms | **Full-size simulations only**: in the R test runs every year with an event of the rarer Poisson peril also has an event of the other one (Aviation and Health-PA-WC: 39,214 common years instead of about 1,900, correlation of the numbers of events 0.90); the 1-in-200 sum of the perils' annual losses is up to 19 % higher than for independent perils. **None on the ReMetrica catfiles**: the downsizing picks different years for each peril and renumbers them, which removes the dependence (common years and 1-in-200 sum of the perils within Monte Carlo noise of independence, ±1 %). Only the full-size catfiles, not used by ReMetrica, are affected | one random stream per peril, from the fixed seed and the entity, peril, zone and currency codes (see BUG-007 in detail below) |
| BUG-008 | `0-DistributionS4.R`, `write.distr(Custom)` | The table of a custom LoB is written to `Custom Distribution-<date and time to the second>.csv`, and `Severity_<LoB>.csv` points to it by its absolute path | **Wrong record of the calibration** (these files only document the inputs and outputs; the catfile, simulated from the laws in memory, is right): two custom LoBs written in the same second share one file, the second table overwriting the first. In the R test run mixed/Construction, `Severity_Engineering_CAR.csv` and `Severity_Liability_General.csv` both point to the same file, which holds the Liability_General table. The absolute path also breaks once the outputs are moved to another machine | one table per custom LoB, `Severity_<LoB>_table.csv`, referenced by its bare name next to the Severity file |
| BUG-009 | `3-random_loss_generatorfunctions.R`, `create_STEC_AEP_OEP_per_lob` | The catfile is assumed to have 50,000 years (`setdiff(1:50000, ...)`, `ceiling(1/RP * 50000)`), whatever the catfile size of the run | **Wrong STEC and catfile AEP / OEP** when the catfile size (`simulation_catfile` of user_choice_parameters.xlsx, recorded as "Cat-file target size" in the Input_parameters sheet of the Result Report) is not 50,000: with fewer years, the missing years up to 50,000 are filled with zeros, which lowers the mean and the AEP at RP 200 (synthetic R case with 2,000 catfile years: STEC 3.19 M instead of 25.96 M). None with the default size of 50,000 (all the R test runs) | the catfile years of the run |

## BUG-007 in detail: one seed for every peril

**Mechanism.** R calls `set.seed(Target.year)` before simulating each peril, so every
peril of a year starts from the same seed and draws the same list of random numbers.
The number of events of year k is drawn from the same uniform `u_k` for every peril. For
Poisson frequencies (inversion), a peril with mean λ has an event in year k when
`u_k > exp(-λ)`. Each peril has its own frequency, but with a shared `u_k`:

| Year | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|
| shared `u` | 0.12 | **0.97** | 0.45 | **0.955** | 0.30 | **0.99** | 0.60 | 0.20 | **0.958** | 0.80 |
| Aviation, λ = 0.05 (event if `u > 0.951`), 10 M per event | – | 10 | – | 10 | – | 10 | – | – | 10 | – |
| Health, λ = 0.04 (event if `u > 0.961`), 8 M per event | – | 8 | – | – | – | 8 | – | – | – | – |
| sum of the year | 0 | **18** | 0 | 10 | 0 | **18** | 0 | 0 | 10 | 0 |

Whenever Health has an event (`u > 0.961`), Aviation has one too (`0.961 > 0.951`): the
costly years of the perils fall together by construction. With independent random
numbers, both perils hit the same year in 5 % × 4 % = 0.2 % of the years only.
Negative Binomial perils escape it only because `rnbinom` consumes the random numbers
differently.

**Measured on the R test runs** (`validation/parity/extract_r_event_years.py`, test BUG-007):

| | Years with an event in both Aviation and Health-PA-WC (1,000,000 years) |
|---|---|
| independent perils | about 1,900 |
| R | **39,214** (every Health year), correlation of the numbers of events 0.90 |
| Python | about 1,900 |

**Consequence.** Each peril taken alone is right. The model assumes the perils
independent, but R makes them dependent without anyone having chosen, parametrised or
validated it. Adding the full-size catfiles of several perils year by year gives a
wrong portfolio total: the 1-in-200 sum of the perils is 19 % too high on the
multi_peril test case (7 % on mixed).

**Why the ReMetrica catfiles are not affected.** The downsizing keeps a different set
of years for each peril (every 20th year of its own AEP ranking) and renumbers them, so
year k of one catfile no longer comes from the same draw as year k of another one: on
the downsized catfiles of the R test runs, the common years and the 1-in-200 sum of the
perils are those of independent perils (±1 %). The deliverables are right, but through a
side effect of the downsizing, not by design; the full-size catfiles stay dependent.

**Same peril in two entities.** The seed is the same for every run of a target year,
so two entities modelling the same peril are in the same situation, more strongly: with
the same frequency their event years are identical. Aviation of the multi_peril (France)
and mixed (Belgium) test runs: 48,702 common years out of 48,702 (independent entities:
about 2,372), correlation of the annual losses 0.94; the 1-in-200 sum of the two
full-size catfiles is 15.6 % above independent entities (almost the sum of their
1-in-200 losses). After downsizing: 107 common years (about 119 if independent), sum
within 1 % of independence.

**Monte Carlo errors in the same direction for every peril.** With one seed for every
peril, the simulation errors of R are not independent across perils: on the 22 perils of
the R-compatible sample folder (`validation/generators/generate_r_compatible_inputs.py`, target year
2027), R's full-simulation mean annual loss is below the exact mean of the model
(Σ λ (1 − miss factor) E[min(X, PML)]) for 21 perils out of 22 (mean z −1.28, about
−0.45 %), while Python's is centred on it (mean z −0.22, 9 above out of 22). Run again
with target years 2028 and 2031 only (the seed of R, nothing else changed;
`validation/parity/check_r_seed_effect.py`), 8 of these
perils go the other way: mean z +0.33 (6 above out of 8) and +0.73 (7 out of 8), against
−1.88 (0 out of 8) in 2027. Each R peril is right on its own; across perils, the 22 R
results are close to a single draw, which happened to be low in 2027. A comparison of R
and Python over many perils therefore shows a common shift of a fraction of a standard
error: it is this effect, not a difference of model.

**Python.** Each peril has its own random stream: seed = SIMULATION_SEED (20240101)
combined with a key of the peril (entity, peril, zone and currency codes;
`multiline.simulation.peril_seed`). Results stay reproducible, independent of the target
year and of the other perils of the run, and the perils are independent by
construction, full-size simulations included.

## Other defects

Found while porting and by the large comparison of
`validation/parity/compare_distributions_with_r.py` (58,000 comparisons, Excel report in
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
`2-fit_custom.R`, and by the large comparison of `validation/parity/compare_calibration_with_r.py`
(28,800 fits, 0 unexplained difference, Excel report in `../o_py_multiline_migration/parity/`).

| R source | Defect | Effect on the R results | Python |
|---|---|---|---|
| `2-fit_scenarios.R` (choice of the law) | A failed fit of the chosen law stops the whole run with an R error, without saying which LoB or why | the run fails | blocking error CAL-FIT-FAILED naming the LoB, the reason and the laws that can be fitted; the other perils run (CAL-006, CAL-007) |
| `fit.scenariosOEP.*` | Parameters that define no law (e.g. σ ≤ 0, ξ = NaN), or laws with an infinite error whose losses are far from the scenarios, are kept | invalid severities if such a law is chosen (only on infeasible or degenerate scenarios in the comparison grid) | fit reported as failed (CAL-006) |
| `error_function` (fitting error) | The error compares return periods computed through the cdf; for a GPD ending just above Loss2 (very negative ξ, RP1 close to the smallest feasible return period) the cdf at Loss2 is ill-conditioned: errors of 1e3 to Inf for laws that do go through both scenarios (losses within 1e-15) | misleading `fitting_errors.csv`; the law itself is right | error kept for display; the scenarios are judged on the OEP losses at RP1 and RP2 (CAL-010) |
| `fit.scenariosOEP.*.RTPareto` | With Loss2 = PML, Loss2 has no finite return period: Poisson fails, the Negative Binomial returns rounding noise (Σ pmf = 1 or 1 − ulp) | arbitrary α when such a LoB chooses the Pareto RT | fit reported as failed with the reason (CAL-007) |
| `fit.scenariosOEP.*` | No message when the chosen law misses the scenarios (Pareto RT: fitting errors up to 2,278 in the R test runs) | silent | warning CAL-SCENARIO-GAP with the fitted losses and the laws that reproduce both scenarios (CAL-008) |
| `fit.scenariosOEP.*.GPareto` | No message when the fitted GPD is bounded below the PML (ξ < 0) | silent: e.g. Liability_General of the R test runs ends at 23.7 M for a PML of 100 M | warning CAL-BOUNDED-LAW (CAL-010) |
| `PS6_multiline_main_eframe_Local.R`, `2-fit_custom.R` | `set.seed` called inside the custom LoB loop | none: no random number is drawn by the custom fit | one seed per peril for the simulation (BUG-007) |
| `2-fit_scenarios_poisson.R`, `2-fit_custom.R` | Dead code: `LPoisson.*`, `FPoisson.Custom`, `BinNeg.Custom` | none | not ported |

The 5 % gap between the R simulated loss of Liability_General at RP 50 (2.849 M) and its
scenario (3 M) is not a calibration defect: the fitted law gives 3 M at RP 50 exactly
(PAR-002). 2.849 M is the loss at RP 49.3, a 1.3 % difference in probability (Monte Carlo
noise) amplified by a steep OEP (elasticity about 4.5 near the smallest feasible return
period 40.5). Confirmed in phase 4 (PAR-003): with 1,000,000 years the 95 % Monte Carlo
band of the simulated loss at RP 50 is 2.85 M to 3.15 M; R's value is inside it.

## Other defects of the simulation

Found while porting `3-random_loss_generator.R` and `3-random_loss_generatorfunctions.R`,
and by the statistical comparison of `validation/parity/compare_simulation_with_r.py` (20 perils x
1,000,000 years run through R's own `multiline_losses`, 0 unexplained difference).

| R source | Defect | Effect on the R results | Python |
|---|---|---|---|
| `3-random_loss_generator.R` | The loop adding simulated years until the loss at RP 200 is within 1 % is dead code: `auto_trials` is always FALSE. Had it run, its `set.seed` inside the loop would have repeated the same random numbers | none (the loop runs once) | number of years asked; warning SIM-PRECISION when the 95 % band of a scenario loss exceeds ±10 % (SIM-008) |
| `3-random_loss_generator.R` (Scenarios_RP) | Simulated scenario losses interpolated between the quantiles at the two nearest integer return periods; NA for a return period above 1,000 (the curve stops at 1,000 then jumps to 2,000) | small interpolation error; no check of a scenario beyond RP 1,000 | empirical quantile at the exact return period, with its 95 % band (SIM-007) |
| `3-random_loss_generator.R` | The file "Full simulation size - AEP and OEP" holds the OEP only | the full-size AEP curve is not written | both curves (phase 5) |
| `3-random_loss_generatorfunctions.R` (`chol`) | A positive semi-definite but singular correlation matrix (other than LoBs at 1) stops the run | the run fails on a valid matrix | factorised through its eigenvalues (SIM-002) |
| `3-random_loss_generatorfunctions.R` (`get_correlated_sample`) | The simulated correlation check covers only the reduced matrix (a LoB at 1 with another one is missing) | incomplete check | correlation of all the LoBs (SIM-002) |

## Other defects of the downsizing and outputs

Found while porting the downsizing of `3-random_loss_generator.R`, the outputs of
`2-fit_scenarios.R` and `2-fit_frequency_functions.R`, and by the exact comparison of
`validation/parity/compare_downsizing_with_r.py` (Python applied to R's own simulations: 700
comparisons, 0 unexplained difference, Excel report in `../o_py_multiline_migration/parity/`).

| R source | Defect | Effect on the R results | Python |
|---|---|---|---|
| `3-random_loss_generator.R` | The check of the number of catfile events against the last event ID of the peril is commented out | event IDs beyond the range of the peril can be written silently, overlapping another peril in ReMetrica | error OUT-CATFILE on the peril, the other perils go on (DWN-003, OUT-004); the input check CHK-EVENT-IDS already stops a peril whose range is clearly too small |
| `2-fit_scenarios.R` | The global `fitting_errors.csv` and `option_choices.csv` are rewritten for each LoB | only the last LoB is kept in these files (the per-LoB files are complete) | one `fitting_errors.csv` with every LoB and law (OUT-002) |
| `2-fit_frequency_functions.R` (`Frequency.csv`) | The separator and decimal mark of `Frequency.csv` vary between runs: `,` / `.` in mixed/Marine, `;` / `,` in the other R test runs | a file read with the wrong format gives wrong values | always `,` and `.` (decision for every output CSV file) |
| `3-random_loss_generator.R` (full-size catfile, `fwrite`) | The full-size catfile and the ReMetrica catfile (`write.csv`) round the same losses to 15 significant digits separately; for about 5 % of the events the 15th digit differs | none for ReMetrica (relative gap below 1e-14); seen when the two files are compared | one number format for both files (OUT-001) |

## Other defects of the Result Report

Found while replacing the R Result Report (`4-create_output.R` and the template
`0_templates/P_XXX_S6_M_ManMade_Result_report_.xlsx`) by `report.html` and
`<peril>/result_report.xlsx` (phase 6).

| R source | Defect | Effect on the R results | Python |
|---|---|---|---|
| `4-create_output.R` | Every result, the whole ReMetrica catfile included (one row per event and LoB), is written as label / value rows in the sheet "Raw data", and only one overflow sheet "Raw data2" is planned when the rows exceed the Excel limit of 1,048,575 | a catfile of more than about 2.1 million event-LoB values (e.g. 450,000 events on 5 LoBs) does not fit in the two sheets: the Result Report cannot be written as expected at the end of a long run | no raw data and no copy of the catfile in the report (decision of 2026-12-21): the catfile is its own CSV file; the report holds summaries only (RPT-008) |
| `3-random_loss_generator.R` (copy of the catfile for the report) | Above 65,534 events, `res_CF_dwnzd[min(nrow(res_CF_dwnzd), 65534),]` keeps one row (event number 65,534) instead of the first 65,534 rows, and the flag says "Truncated reporting" | the sheet Catfile of the Result Report holds a single event; the ReMetrica catfile CSV is not affected | no copy of the catfile in the report (decision); the CSV is the catfile |
| `4-create_output.R` | `value = c(as.character(...), ...)` turns every value into text; the template converts it back with `NUMBERVALUE` formulas | the numbers of the report depend on a text round trip and on the Excel formulas of the template | numbers written as numbers (RPT-008) |
