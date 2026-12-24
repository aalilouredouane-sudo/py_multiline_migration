# Differences between the R tool and the Python tool

Every difference between the R tool (PS6 CAT Man-Made Multiline) and its Python migration,
with its reason, its effect on the results and its evidence. A difference that is not in
this list is a defect.

The evidence is in the evidence package (`validation/build_evidence_package.py`): one Excel
workbook and one Word summary per migration phase, the R coverage table of each phase
(`tests/phases.py`) and the large R vs Python comparisons. The detail of each R bug is in
[r_bugs.md](r_bugs.md), the model limitations kept from R are in
[limitations.md](limitations.md), and each test is described in
[test_catalogue.md](test_catalogue.md).

## What is the same

The model is the same: same inputs, same frequency model (Poisson or Negative Binomial by
moments, thinned by the miss factors), same severity laws, the same fits on the two scenarios,
same Gaussian copula, PML cap, same downsizing of the full simulation to the ReMetrica
catfile, same STEC (AEP at RP 200 minus the mean annual loss of the catfile), and the same
ReMetrica files.

| Step | Proof |
|---|---|
| Severity laws (cdf, quantile, mean, ReMetrica parameters) | 58,000 values compared with R and with exact values (phase 2) |
| Calibration of the laws on the scenarios | 28,800 fits identical to R, bit for bit, including R's Nelder-Mead (phase 3) |
| Simulation | same distribution as R: 20 perils of 1,000,000 years compared statistically, 0 unexplained difference (phase 4) |
| Downsizing, catfile, STEC | identical to R, bit for bit, on R's own simulations: 700 comparisons (phase 5) |
| Whole tool | the 3 test cases and the real example `granularity1` run by R and by Python on the same inputs: 377 comparisons, 0 unexplained difference, largest z-score 2.5 (phase 7) |

## 1. Differences in the results

These change numbers in the outputs. All but the first one are R bugs that Python fixes.

| Topic | R | Python | Reason | Effect on the results | Evidence |
|---|---|---|---|---|---|
| Random numbers | R's generator (Mersenne Twister), `set.seed(Target.year)` | random numbers at fixed addresses (SplitMix64 finaliser of the address: seed of the peril, year, rank of the event in the year, LoB name), number of events by inversion of the frequency cdf, fixed seed 20240101 and one stream per peril | Python cannot reproduce R's random draws; the seed no longer depends on the year (decision of 2026-12-20); fixed addresses give common random numbers to the year-on-year steps, so that a run gives the same results with or without year-on-year analysis (decision of 2026-12-22) | simulated figures differ from R's by Monte Carlo noise only, within the precision of the simulation; the same inputs always give the same results, whatever the year | SIM, PAR-003, PAR-006, E2E-002, phase 7 comparison |
| Same seed for every peril (BUG-007) | every peril of a year starts from the same seed: perils with the same frequency law draw the same event counts | one random stream per peril (entity, peril, zone, currency, year) | the perils must be independent | full-size simulations of two perils no longer artificially dependent; no effect on a catfile taken alone | BUG-007, SIM-009 |
| LoB order (BUG-001) | `Distributions_LoB.csv` read by row position after the LoBs were reordered by the correlation matrix | every input keyed by LoB name | **severe R bug**: a LoB can be fitted with another LoB's law | when the files list the LoBs in different orders, the R results are wrong (STEC −29 % on the test case); Python is right | BUG-001 |
| STEC with a catfile other than 50,000 years (BUG-009) | the catfile is assumed to have 50,000 years | the catfile years of the run | R bug | R's STEC and catfile curves are wrong when the catfile size is not 50,000; identical otherwise | BUG-009, DWN-005 |
| Peril mixing scenario and custom LoBs (BUG-006) | the run fails | runs | R bug | Python gives results where R gave none | BUG-006 |
| Singular correlation matrix (positive semi-definite, other than LoBs at 100 %) | `chol` fails, the run stops | factorised through its eigenvalues | R defect | Python gives results where R gave none | SIM-002 |
| GPD quantile below the smallest feasible return period (BUG-003) | loss below the threshold, even negative | no value | R bug | only the theoretical backtest of such a return period | BUG-003 |
| Simulated scenario losses (backtest) | interpolated between the two nearest integer return periods, none above RP 1,000 | empirical quantile at the exact return period, with z-score and 95 % band | more accurate, and gives the precision of the simulation | the backtest values differ slightly from R's interpolation; not used by ReMetrica | SIM-007, PAR-003 |

## 2. Differences in the output files

The numbers are the same; the files are organised differently.

| Topic | R | Python | Reason | Evidence |
|---|---|---|---|---|
| Catfile name | `<year>_<entity>_<legal entity>_<peril>_XX_<currency>_<zone>.csv` | `<year>_<entity>_<peril>_XX_<currency>_<zone>.csv` | legal entity removed (decision of 2026-12-20) | OUT-003, phase 7 comparison |
| Catfile text | `write.csv` | same text: quoted header and model ID, 15 significant digits in R's notation, Windows line endings (CRLF) as R wrote them on the entities' PCs | byte-compatible with what ReMetrica received (decision of 2026-12-22) | OUT-001, OUT-003 |
| CSV format of the other outputs | separator and decimal mark of the run settings, varying between runs | always `,` and `.`, CRLF | one format, readable everywhere | E2E-001 |
| Output folders | `Central/Outputs/1.Frequency`, `2.Severity`, `3.Reporting`, AoC step folders | `<run>/<peril>/calibration`, `backtests`, `catfile`, `plots`; run files at the root; copy of the inputs | clearer; the AoC folders come with the YoY topic | OUT-003, APP-005 |
| Frequency file | `Frequency.csv` without the variance for the Negative Binomial (BUG-004) | `frequency.csv` with the variance | R bug | BUG-004, OUT-002 |
| Custom severity table (BUG-008) | one table file named with the date and time, shared by every custom LoB, referenced by an absolute path | one table per custom LoB, relative name | R bug: the record of the calibration was wrong | BUG-008, OUT-002 |
| Fitting errors | `fitting_errors.csv` and `option_choices.csv` overwritten by each LoB | one `fitting_errors.csv` for every LoB and law | R defect | OUT-002 |
| Full-size AEP / OEP | the file holds the OEP only | AEP and OEP | R defect | OUT-003 |
| Result Report | Excel template with the sheets Raw data, Raw data2 and Catfile | `report.html` per run and a short `result_report.xlsx` per peril, no raw data and no copy of the catfile | the R report was disliked; its raw data sheets overflow and its catfile copy keeps one event above 65,534 events (R defects) | RPT-001 to RPT-009 |
| RData file | saved | removed | not used by the entities (decision) | - |
| Plots | jpeg | PNG, optional (Run setting) | - | OUT-003 |
| Checks of the run | few messages; R stops at the first error | `input_checks.csv`, `summary.xlsx`, `run.log` with every error and warning | migration requirement | CHK, APP |

## 3. Differences in the inputs and in the use of the tool

| Topic | R | Python | Reason | Evidence |
|---|---|---|---|---|
| Run settings | `user_choice_parameters.xlsx` in each peril folder, hard-coded paths in the R script | one `parameters.xlsx` (sheet Run, one row per peril in sheet Perils), no path to edit; the legacy user_choice files are still read | user friendliness; entities never edit code | INP-016 to INP-024, APP-002 |
| CSV input format | chosen by the user | detected automatically | fewer mistakes | INP-001 to INP-010 |
| Entity, zone, currency | fixed lists | free values (the lists are suggestions); the peril stays checked | decision of 2026-12-20 | INP-013 to INP-015, CHK-019, CHK-024 |
| Legal entity, "Billions" unit | asked | removed | decision of 2026-12-20 | INP-023 |
| Input errors | R stops, often later and without saying where | every problem of every peril listed with file, line and hint; a faulty peril does not stop the others | migration requirement | CHK, APP-004 |
| Calibration problems | a failed fit stops the run; silent when the chosen law misses the scenarios or is bounded below the PML | error naming the LoB and the laws that can be fitted; warnings CAL-SCENARIO-GAP, CAL-BOUNDED-LAW | migration requirement | CAL-007 to CAL-010 |
| Precision of the simulation | loop adding years (dead code) | warning SIM-PRECISION when the simulation is too short | R's loop never ran | SIM-008 |
| Pareto Right Truncated | allowed | allowed with a warning (one free parameter: generally cannot match both scenarios) | to be removed after the migration | CHK-PARETO-RT |
| Launch | edit the paths in the R script, run in R | `python main.py <inputs>`, or optionally double-click `run_multiline.bat` on Windows | no code to edit | APP-001, WIN-008 |
| Windows robustness | - | invalid run names corrected, long paths announced, Excel lock files ignored, clear messages on a missing drive, an unexpected error, an old Python or a failed package installation | entities use Windows | WIN-001 to WIN-008 |

## 4. Not migrated

| Topic | R | Status |
|---|---|---|
| Analysis of change (AoC) | 8 steps comparing N-1 and N, N-1 inputs copied into AoC step folders, N-1 read back from its Result Report once opened and saved in Excel; Step0 already leaves out the LoBs absent from N, so it is not the published N-1; severity points in one step; miss factors after the correlations; one seed per step (Step7: the seed of N alone) | replaced by the year-on-year analysis (tool/docs/yoy.md): N-1 input folder given in the Run sheet, published N-1 read in its catfile (step 0a), steps 0b to 9 with common random numbers. Against an R AoC run on 7 perils with known changes: same figures within Monte Carlo noise for every state computed by both tools (0 unexplained, max abs(z) 2.10; PAR-007, validation/parity/compare_yoy_with_r.py). `AoC_bool` is not converted: the year-on-year analysis is asked for in the Run sheet |
| Decision Helper (`severity choice/`) | separate tool fitting the laws without the simulation | post-migration; every run already fits the 4 laws and shows them in `fitting_errors.csv` and the calibration charts of `report.html` |
| Dead code of the R tool | functions never called | not ported (listed as "Dropped (dead code)" in the R coverage of each phase) |
