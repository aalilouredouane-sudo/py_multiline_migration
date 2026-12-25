# Checks

Every error and warning of a run has a stable code. The console shows them as they come, with
their level in front (`WARNING`, `ERROR`); `logs/input_checks.csv` lists them all (peril, code,
file, location, message, hint) and `summary.xlsx` and `report.html` show them per peril.

## Input checks

Every problem of a peril is reported in one run (file, line or LoB, hint); a peril with
an error is skipped and the other perils go on. Errors block the peril, warnings do not.
An error in the Run sheet stops the run; an error in a Perils row blocks that row only,
but the run ends with exit code 1.

| Code | Check |
|---|---|
| `CHK-FILE-MISSING`, `CHK-FILE-FORMAT`, `CHK-COLUMNS`, `CHK-NUMBER` | files present, readable, expected columns, valid numbers |
| `CHK-DUPLICATE-LOB`, `CHK-LOB-SETS`, `CHK-LOB-BOTH` | same LoBs in every file, no duplicate, scenario xor custom |
| `CHK-MISS-FACTOR` | miss factor in [0, 1) |
| `CHK-CORR-SHAPE`, `-SYMMETRY`, `-DIAGONAL`, `-RANGE`, `-PSD` | valid correlation matrix (positive semi-definite) |
| `CHK-SCENARIO-VALUES` | threshold < loss RP1 < loss RP2 <= PML, 1 < RP1 < RP2 |
| `CHK-FEASIBILITY` | each scenario return period is reachable: RP > 1 / P(at least one event hitting the LoB) |
| `CHK-LAW`, `CHK-PARETO-RT` | known severity law; warning on Pareto Right Truncated (to be removed) |
| `CHK-CUSTOM-TABLE` | custom percentiles from 0 to 1, increasing losses |
| `CHK-PARAM-MISSING`, `CHK-PARAM-VALUE`, `CHK-FREQUENCY` | peril parameters valid; warning when variance < mean |
| `CHK-EVENT-IDS`, `CHK-CATFILE-NAME` | event ID range large enough; perils write distinct catfiles |
| `CHK-RUN-SETTINGS` | `parameters.xlsx` present, valid run settings |
| `CHK-RUN-NAME` (warning) | a run name Windows refuses as a folder name (`< > : " / \ | ? *`, trailing dot, CON, NUL...) is corrected |
| `RUN-PATH-LENGTH` (warning) | an output path is longer than the 259 characters Windows accepts by default: choose a shorter output folder |
| `RUN-SNAPSHOT` (warning) | the copy of the inputs is incomplete (a file open in another program); the run goes on |
| `CHK-PERIL-ROW`, `CHK-PERIL-FOLDER`, `CHK-PERIL-NOT-LISTED` | Perils sheet: one row per folder, each with a folder; listed folders exist and hold the CSV files; every peril folder listed |

## Calibration, year-on-year, decision helper and simulation

After the checks, each peril without error is calibrated:

| Code | Check |
|---|---|
| `CAL-FIT-FAILED` (error) | the chosen severity law cannot be fitted on the scenarios; the hint lists the laws that can |
| `CAL-SCENARIO-GAP` (warning) | the fitted law misses a scenario by more than 1 % (Pareto Right Truncated): fitted losses and the laws that reproduce both scenarios |
| `CAL-BOUNDED-LAW` (warning) | the fitted Generalized Pareto has an upper bound below the PML (shape < 0) |

When a previous year folder is given (year-on-year analysis), its problems never block the N
run; they are listed in `input_checks.csv` (previous year perils as `previous year/<folder>`):

| Code | Check |
|---|---|
| `YOY-FOLDER` (error) | the previous year folder is missing, unreadable, not in the current format (convert it) or holds no peril (warning: it is the input folder itself) |
| `YOY-PREVIOUS-INPUTS` (error) | a previous year peril has input errors (its errors are listed) |
| `YOY-PERIL-MATCH` | warning: N peril without previous year peril (new peril), previous year peril without N peril; error: several matches |
| `YOY-MAPPING` (error) | `LoB_mapping_previous_year.csv`: columns, unknown LoB, LoB mapped twice or onto a kept LoB (split / merge) |
| `YOY-RENAME` (warning) | a peril has both LoBs of the previous year absent from N and LoBs of N absent from the previous year: if it is a rename, declare it in `LoB_mapping_previous_year.csv` |
| `YOY-CURRENCY` (error) | different currency in the two years: no year-on-year analysis for the peril |
| `YOY-PUBLISHED` (warning) | published figures of the previous year (step 0a): no output folder, catfile not found or several, catfile unreadable, report (`details/stec.csv`) different from the catfile (the catfile is used) |
| `YOY-DEFERRED`, `YOY-CHECK` (warnings), `YOY-STEPS` (error) | a switch deferred to the next step (invalid mix of the two years); step 8 different from the N run (internal check); steps of a peril not done |
| `YOY-TARGET-YEAR` (warning) | previous year target year not before N (the target year only names the files: a wrong folder?) |

The run ends with the list of the year-on-year errors and their reasons.

A decision helper run (type `decision-helper`) adds its flags, warnings located on the LoB
([decision_helper.md](decision_helper.md) section 6):

| Code | Flag |
|---|---|
| `DH-LAW-MATTERS` | the Lognormal, Weibull and GPD differ by more than 10 % at RP 200: the choice of law changes the result |
| `DH-GPD-HEAVY`, `DH-GPD-BOUNDED` | the GPD through the scenarios has an infinite mean (ξ ≥ 1) or ends below the PML (ξ < 0): review the scenarios |
| `DH-PML-REACHED` | the proposed law or the current law reaches the PML at or before RP 200 |
| `DH-NO-PROPOSAL` | the Lognormal does not reproduce the scenarios: no law proposed |
| `DH-CURRENT-LAW` | `Distributions_LoB.csv` has an unknown law or misses a LoB (in this run its problems are warnings) |

Each calibrated peril is then simulated; `run.log` shows, per LoB and scenario return
period, the simulated loss, the scenario and the 95 % Monte Carlo band:

| Code | Check |
|---|---|
| `SIM-PRECISION` (warning) | the 95 % band of a simulated scenario loss is wider than ±10 %: increase the number of simulated years |
