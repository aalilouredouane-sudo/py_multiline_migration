# py_multiline_migration

Python migration of the **PS6 CAT Man-Made Multiline** tool (AXA GRM). The model
estimates man-made catastrophe losses per peril with a scenario-based frequency ×
severity approach: per-LoB severities calibrated on two return-period scenarios,
Gaussian copula between LoBs, miss factors, PML cap, simulation of one million years,
downsizing to a 50,000-year catfile for ReMetrica.

> **Status: migration complete (phase 7, finalisation)**: input reading and checks,
> probability distributions, severity calibration, simulation, downsizing, ReMetrica
> catfile, output files, automatic report, Windows robustness and the final parity with
> the R tool. Every difference with R is listed in [docs/r_differences.md](docs/r_differences.md).

The tool is run locally by entities **without editing any code**: every setting is read
from the input folder.

## Folder structure

```
py_multiline_migration/
├── main.py                  # entry point: python main.py [path/to/inputs]
├── run_multiline.bat        # optional Windows launcher (double-click, or drop an input folder on it)
├── requirements.txt
├── templates/
│   └── parameters.xlsx      # blank parameter workbook to copy into an input folder
├── multiline/               # model package
│   ├── pipeline.py          # run orchestration
│   ├── inputs.py            # reading of the input folder (current and legacy formats)
│   ├── csv_files.py         # CSV reading with automatic format detection
│   ├── checks.py            # input consistency checks
│   ├── workbooks.py         # parameters.xlsx: specifications, generation, reading
│   ├── referential.py       # allowed entities, perils, zones, currencies and their codes
│   ├── frequency.py         # frequency model (Poisson / Negative Binomial, miss factors)
│   ├── distributions.py     # severity laws (Lognormal, Weibull, GPD, Pareto RT, custom table)
│   ├── oep.py               # OEP curve of a LoB: loss at a return period and back
│   ├── calibration.py       # severity laws fitted on the two scenarios of each LoB
│   ├── optimize.py          # Nelder-Mead minimiser (exact port of R's optim)
│   ├── simulation.py        # simulated event losses, annual AEP / OEP, scenario backtest
│   ├── downsizing.py        # downsizing to the ReMetrica catfile, STEC, downsizing backtest
│   ├── outputs.py           # output files of each peril and summary.xlsx
│   ├── report.py            # content of the reports (one plain dictionary per peril)
│   ├── report_html.py       # report.html of the run (self-contained, interactive charts)
│   ├── report_excel.py      # result_report.xlsx of each peril
│   ├── model.py             # data model of the inputs
│   ├── issues.py            # collection of input problems
│   ├── legacy.py            # conversion of legacy (R) input folders
│   ├── yoy_inputs.py        # year-on-year analysis: inputs of the previous year (docs/yoy.md)
│   ├── yoy.py               # year-on-year analysis: step engine (steps 0b to 9)
│   ├── yoy_outputs.py       # year-on-year analysis: tables, waterfall, report content
│   └── logs.py              # console + run.log logging
├── tests/                   # traceable tests (see docs/testing.md)
│   ├── evidence.py          # documented test case recording numerical evidence
│   ├── phases.py            # migration phases: their tests and their coverage of the R tool
│   ├── builders.py          # synthetic input folders for the tests
│   ├── test_*.py
│   └── data/
│       ├── generate_test_inputs.py   # generates the test input cases (legacy R format)
│       ├── inputs/                   # multi_peril, multi_lob, mixed
│       └── r_reference/              # frozen extracts of the R outputs
├── tools/
│   ├── convert_legacy_inputs.py  # converts a legacy input folder to the current format
│   ├── make_templates.py         # regenerates templates/parameters.xlsx
│   ├── generate_sample_inputs.py # sample input folder: 6 entities, 1 to 6 perils each, 1 to 20 LoBs per peril
│   ├── generate_r_compatible_inputs.py # same, restricted to what the R tool runs (no mixed custom/scenario peril, R perils only)
│   ├── run_tests.py              # runs the tests and stores the test report
│   ├── build_evidence_package.py # evidence package per migration phase (Excel + Word)
│   ├── run_r_reference.py        # runs the legacy R tool on a test case
│   ├── dump_r_fits.R             # dumps the R fitted models from the RData
│   ├── dump_r_distributions.R    # evaluates the R distribution functions on a grid of cases
│   ├── compare_distributions_with_r.py  # large R / Python / exact comparison, Excel report
│   ├── r_eval_distributions.R    # R side of the comparison
│   ├── compare_calibration_with_r.py    # R / Python comparison of 28,800 severity fits, Excel report
│   ├── r_eval_calibration.R      # R side of the calibration comparison
│   ├── dump_r_calibration.py     # freezes R fits and optim() results for the tests
│   ├── dump_r_optim.R            # R optim() on the Nelder-Mead test functions
│   ├── compare_simulation_with_r.py     # statistical R / Python comparison of 20 simulated perils, Excel report
│   ├── r_eval_simulation.R       # R side of the simulation comparison (R's own simulation function)
│   ├── dump_r_quantiles.R        # freezes R's quantile(type = 4) for the tests
│   ├── extract_r_event_years.py  # freezes the event years of the full-size R simulations
│   ├── dump_r_downsizing.R       # freezes R's downsizing and STEC (synthetic case, R catfiles)
│   ├── compare_downsizing_with_r.py     # exact R / Python comparison of the downsizing and catfile, Excel report
│   ├── compare_end_to_end_with_r.py     # final parity: whole R tool vs whole Python tool, Excel report
│   ├── compare_sample_with_r.py         # R vs Python on every peril of a sample folder: comparisons, coherence checks, STEC reconciliation
│   ├── generate_previous_year_inputs.py # N-1 folder with known changes from an N folder; --run: both years run, changes found checked
│   ├── check_yoy_standalone.py   # every year-on-year step against a standalone run of its inputs
│   ├── study_yoy_sensitivity.py  # one-off study: one input scaled by factors, the year-on-year effect checked (step, monotony, direction)
│   ├── study_yoy_order.py        # one-off study: year-on-year steps in the tool order and in the reverse order
│   ├── compare_yoy_with_r.py     # year-on-year analysis against the R AoC (same states, z-scores), Excel report
│   ├── r_recalculate_report.R    # stands in for opening the N-1 R Result Report in Excel (values of Input_parameters)
│   ├── r_dump_aoc_steps.R        # figures and standard errors of every step of an R AoC run
│   ├── check_r_seed_effect.py           # R mean vs exact model mean for several target years: R's common shift is its seed (BUG-007)
│   └── extract_r_reference.py    # freezes the R reference extracts
└── docs/
    ├── testing.md           # test documentation rules
    ├── r_differences.md     # every difference between the R tool and the Python tool, justified
    ├── r_bugs.md            # bugs of the R tool found and fixed by the migration
    ├── limitations.md       # known limitations of the model (to review after the migration)
    └── test_catalogue.md    # generated catalogue of all tests
```

### Input folder

```
inputs/
├── parameters.xlsx                       sheet Run (run settings) + sheet Perils (one row per peril)
└── <peril>/                              one folder per peril, at any depth
    ├── Multiline_miss_factors.csv        LoBName, MissFactor
    ├── Multiline_severity_correlation_matrix.csv
    ├── Multiline_loss_scenarios.csv      LoBName, Threshold, RP1, Loss_RP1, RP2, Loss_RP2, Limit
    ├── Distributions_LoB.csv             LoBName, Distribution (scenario LoBs)
    ├── Multiline_loss_custom.csv         Percentile + one column per custom LoB
    └── LoB_mapping_previous_year.csv     optional, year-on-year: LoB_previous_year, LoB (renamed LoBs)
```

- **CSV format detected automatically**: English (`,` and `.`), French (`;` and `,`),
  German (`;` and `.`) or tab-separated; UTF-8 or Windows encoding; thousands separators
  ignored. An ambiguous file is rejected, never guessed.
- **LoBs are matched by name**: the order of the rows and columns does not matter (the R
  tool assigned severities by row position, see test BUG-001).
- **Keep the LoB names from one year to the next.** The random numbers of a LoB are tied to its
  name: renaming a LoB moves its figures by Monte Carlo noise, and the year-on-year analysis can
  only follow it if the rename is declared in `LoB_mapping_previous_year.csv`. An undeclared
  rename is shown as a LoB removed (step 1) and a LoB added (step 9), and its changes of inputs
  are no longer isolated at steps 2 to 8 (warning `YOY-RENAME`). A declared rename is followed
  through every step; its Monte Carlo noise is shown at step 9.
- **Scenario and custom LoBs can be mixed in one peril**: each LoB is either in
  `Multiline_loss_scenarios.csv` (fitted law) or in `Multiline_loss_custom.csv`
  (percentile table), never both. Both kinds are simulated the same way: one correlated
  normal variate per LoB (Gaussian copula on the full matrix), the peril frequency
  thinned by the LoB's miss factor, the loss read from the LoB's own severity, and the
  event total summed over all the LoBs. The entities do not use this mix today; the
  R tool could not run it (BUG-006).
- **Peril folders are listed in `parameters.xlsx`** (sheet Perils, column "Peril folder",
  path relative to the input folder, e.g. `Marine` or `AXA France/Marine`; `/` or `\`,
  case ignored). A peril folder is a folder holding `Multiline_miss_factors.csv`.
- **Several entities**: one input folder can hold the perils of several entities, with
  one `parameters.xlsx` for the whole run: one row of the Perils sheet per entity x peril,
  each with its own entity, zone, currency and frequency, e.g. folders
  `AXA France/Marine` and `AXA UK/Marine` (see `tools/generate_sample_inputs.py`). An
  entity can also keep its own input folder and `parameters.xlsx` and run alone. The
  report of a run with several entities groups the perils by entity.
- **Legacy format**: a peril folder not listed in the Perils sheet but holding
  `user_choice/user_choice_parameters.xlsx` is still read, and the default run settings are
  used when `parameters.xlsx` is absent. A legacy input folder that is itself a peril folder
  (as the example of the R tool) can be run as it is: the peril is named after the folder.
  Convert a legacy folder once with
  `python tools/convert_legacy_inputs.py <legacy_folder> <new_folder>`.
- **Previous year (year-on-year analysis, in development, docs/yoy.md)**: the cell
  "Previous year input folder" of the Run sheet gives the input folder of the previous year
  (current format, e.g. the `inputs_snapshot` of the previous run; absolute or relative to the
  input folder; the last R input folder is converted once with `tools/convert_legacy_inputs.py`). Its perils are matched with those of N by entity and peril
  (the zone decides between several), whatever their folder names; the LoBs by name, a LoB
  renamed between the two years being listed in `LoB_mapping_previous_year.csv` of the N peril
  folder (one row per renamed LoB; a split or a merge of LoBs is not handled; keep the names
  from one year to the next whenever possible). The previous
  year amounts are converted to the amount unit of N; the currency must be the same. A problem
  with the previous year never stops or changes the N run: the peril then has no
  year-on-year analysis and the run ends with exit code 1. A previous year folder inside the
  input folder is not read as perils of N.

### Parameter workbook `parameters.xlsx`

One workbook for the whole run. Yellow cells are to fill, grey cells are calculated;
drop-down lists give the allowed values and a live check (✔ / ✖) is shown per setting
(sheet Run) and per peril row (sheet Perils, first problem of the row), with a global
status at the top of each sheet. The simulation seed is fixed in the code (identical inputs
always give identical results) and is not a setting.

| Sheet | Section / column | Parameters |
|---|---|---|
| Run | Run | run name, output folder (default: `outputs/` next to the inputs) |
| | Simulation | simulated years (1,000,000), catfile years (50,000; must divide the simulated years) |
| | Outputs | plots, full-size catfile (output CSV files: always `,` separator and `.` decimal) |
| | Year-on-year | previous year input folder (empty: no year-on-year analysis); previous year output folder (published figures; empty: found when the input folder is an `inputs_snapshot`) |
| Perils | Peril folder | folder of the peril CSV files, relative to the input folder |
| | Identification | entity, peril, zone, currency, amount unit, target year |
| | Frequency | annual mean, annual variance (variance > mean: Negative Binomial, otherwise Poisson) |
| | Catfile | first and last event ID (defaults 1 and 1,000,000) |

### Input checks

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
| `CHK-RUN-SETTINGS`, `CHK-LEGACY-AOC` | valid run settings; legacy `AoC_bool = Yes` not used (the year-on-year analysis is asked for in the Run sheet) |
| `CHK-RUN-NAME` (warning) | a run name Windows refuses as a folder name (`< > : " / \ | ? *`, trailing dot, CON, NUL...) is corrected |
| `RUN-PATH-LENGTH` (warning) | an output path is longer than the 259 characters Windows accepts by default: choose a shorter output folder |
| `RUN-SNAPSHOT` (warning) | the copy of the inputs is incomplete (a file open in another program); the run goes on |
| `CHK-PERIL-ROW`, `CHK-PERIL-FOLDER`, `CHK-PERIL-NOT-LISTED` | Perils sheet: one row per folder, each with a folder; listed folders exist and hold the CSV files; every peril folder listed |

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
| `YOY-PUBLISHED` (warning) | published figures of the previous year (step 0a): no output folder, catfile not found or several, catfile unreadable, report (`stec.csv`) different from the catfile (the catfile is used) |
| `YOY-DEFERRED`, `YOY-CHECK` (warnings), `YOY-STEPS` (error) | a switch deferred to the next step (invalid mix of the two years); step 8 different from the N run (internal check); steps of a peril not done |
| `YOY-WRITE` (error) | the year-on-year tables of a peril could not be written |
| `YOY-TARGET-YEAR` (warning) | previous year target year not before N (the target year only names the files: a wrong folder?) |

The run ends with the list of the year-on-year errors and their reasons.

Each calibrated peril is then simulated; the log shows, per LoB and scenario return
period, the simulated loss, the scenario and the 95 % Monte Carlo band:

| Code | Check |
|---|---|
| `SIM-PRECISION` (warning) | the 95 % band of a simulated scenario loss is wider than ±10 %: increase the number of simulated years |

## User guide

1. Install Python 3.11 or later (Windows: from python.org; the installer also installs the
   `py` launcher). Missing packages are installed at the first run; if the installation
   fails (proxy, rights), the message gives the command to type once, or ask your IT support.
2. Prepare the input folder: one folder per peril with its CSV files, and
   `templates/parameters.xlsx` copied to the root. Fill its Run sheet and one row of the
   Perils sheet per peril folder, until both statuses show ✔.
3. Run the tool, either way:
   - from a command prompt in the tool folder: `python main.py path\to\inputs`
     (`py main.py path\to\inputs` on Windows if `python` is not found);
   - optionally on Windows, double-click `run_multiline.bat` (runs the `inputs` folder next
     to it) or drop an input folder on it; the window stays open at the end.
4. Read the summary printed at the end, then open `report.html` in the output folder.
   Exit code: 0 success, 1 errors in the inputs or the outputs (reported in the log and
   `input_checks.csv`), 2 unexpected error (send `run.log` to the model owner).
   Details are in the output folder:

| Output | Content |
|---|---|
| `report.html` | report of the run, opens offline in any browser: overview with one card per peril (status, STEC, AEP / OEP 200, small AEP curve; grouped by entity when the run holds several entities), then per peril the key figures and four tabs: Results (AEP / OEP charts of the catfile and the full simulation), Calibration of every LoB, Backtests (targets against the 95 % band), Inputs and, with a previous year, Year-on-year (waterfall N-1 → N of any column and figure, figures of every step, what changed); checks, model limitations and run settings |
| `reports/<entity>.html` | when the run holds several entities: the same report restricted to the perils of one entity (with the run issues), one file per entity, to read or send without the others |
| `run.log` | full log of the run |
| `summary.xlsx` | one row per peril (status, frequency, events, catfile, STEC), STEC of every LoB, every error and warning; with a previous year, sheet YoY (one row per peril: N-1 published STEC, method effect, effect of each step, N STEC) |
| `input_checks.csv` | every error and warning (peril, code, file, location, message, hint) |
| `inputs_snapshot/` | copy of the inputs used |
| `<peril>/result_report.xlsx` | short result report of the peril (replaces the R Result Report): key figures in millions, results by column, return periods with chart, inputs, calibration, backtests, checks; chart data in sheet Data; with a previous year, sheet YoY (waterfall of the total STEC from N-1 to N, figures of every step, STEC of every LoB by step, what changed) |
| `<peril>/catfile/` | ReMetrica catfile `<year>_<entity>_<peril>_XX_<currency>_<zone>.csv` (same format as the R tool); full-size catfile if asked in the Run sheet |
| `<peril>/calibration/` | `frequency.csv`, `Severity_<LoB>.csv` (ReMetrica parameters; a custom LoB also has `Severity_<LoB>_table.csv`), `fitting_errors.csv` |
| `<peril>/backtests/` | `scenarios.csv` (simulated vs scenario losses), `correlations.csv`, `aep_oep_full_size.csv`, `aep_oep_catfile.csv`, `downsizing.csv` (full simulation vs catfile), `stec.csv` |
| `<peril>/yoy/` | with a previous year: `yoy.csv` (one row per step and column: mean, AEP 200, OEP 200, STEC and their effects; total AEP at RP 10 to 500, diversification benefit, time) and `yoy_changes.csv` (what changed at each step, LoB by LoB, N-1 and N values, deferrals) |
| `<peril>/plots/` | AEP and OEP of the full simulation and of the catfile, total and each LoB (if asked in the Run sheet) |

`<peril>` is the path of the peril folder in the input folder. Every CSV file uses `,` as
separator and `.` as decimal mark.

### Frequency and severity of a fitted LoB

The severity law of a scenario LoB is fitted **given its frequency** (the peril frequency
thinned by the miss factor of the LoB), as in the R tool. The two scenarios are two points of
the OEP curve of the LoB, which combines both (Poisson: P(largest loss of the year > x) =
1 − exp(−λ · (1 − F(x))), λ the frequency of the LoB, F the severity of one event). The fit looks
for the law F that puts the curve through the two points for that λ.

So frequency and scenarios are not two independent levers:

- changing the frequency or the miss factor without changing the scenarios **refits the
  severity**: the losses at the two scenario return periods stay exactly the same; the curve
  moves elsewhere (below the first return period, between the two, beyond the second up to the
  PML), and so do the mean and the AEP;
- more events with the same scenarios means **more, but smaller events**. Example: frequency
  0.10 → 0.15 (+50 %) on a Lognormal LoB with threshold 1 M, 5 M at RP 20 and 40 M at RP 200:
  mean loss of an event 11.2 M → 8.1 M, annual mean loss +8 % only, OEP at RP 20 and RP 200
  unchanged;
- the scenarios set the level of risk at the key return periods; the frequency splits it
  between many small and few large events. To raise the risk of a fitted LoB, review its
  scenarios, not only the frequency;
- a **custom LoB** is different: its table gives the severity of one event directly, without
  return period, so a frequency +50 % gives +50 % on the annual mean loss.

In the year-on-year analysis, this is why the frequency step (step 2) of a peril of fitted LoBs
is usually small (docs/yoy.md).

### Tests

```
python3 tools/run_tests.py                  # full suite, catalogue and stored report
python -m unittest discover tests -v        # plain unittest
python3 tools/build_evidence_package.py     # evidence package of every completed phase
```

The evidence package (`../o_py_multiline_migration/evidence/<timestamp>/`) summarises the
test results in `test_results_summary.docx` and `evidence_index.xlsx`, with one folder per
migration phase (Excel evidence workbook, Word summary, R coverage, R bugs fixed; the
large R vs Python comparisons for the distributions, the calibration, the simulation, the
downsizing and the whole tool). The whole-tool comparison needs the R reference runs, made
once with `python3 tools/run_r_reference.py all` (and `python3 tools/run_r_reference.py
<input folder>` for the real example).

See [docs/testing.md](docs/testing.md) for the documentation rules of the tests and the
R reference workflow, and [docs/test_catalogue.md](docs/test_catalogue.md) for the list of
tests.

## Code description

### `multiline.pipeline`
Reads `parameters.xlsx` and the run settings, finds the peril folders (any folder holding
`Multiline_miss_factors.csv`, or a legacy `user_choice` file), copies the inputs to the output
folder, reads and checks every peril, calibrates, simulates, downsizes and writes the
outputs of the perils in parallel (one worker process per peril; a simulation is released once
written), then writes
`input_checks.csv`, `summary.xlsx`, the reports and the summary. A report that cannot be
written is logged as an error and never stops the run. Returns a
process exit code; errors are logged, never raised to the user.

### `multiline.yoy_inputs`
Year-on-year analysis (docs/yoy.md): reads the previous year folder with the
readers and checks of `multiline.inputs` (current format only: no R-specific code), matches its perils with those of N (entity and
peril codes, then zone), applies the renames of `LoB_mapping_previous_year.csv`, converts the
amounts to the unit of N and checks the currency. Returns, per N peril, the previous year
inputs under the N LoB names with the run settings of the previous year (step 0b). Its
problems go to their own logs, never to the N perils (tests YOY-001 to YOY-008).

### `multiline.yoy`
Year-on-year analysis (docs/yoy.md): the step engine. Step 0a gives the
figures published last year, read in the catfile of the previous year run: in its output folder
(`<peril>/catfile/`, checked against its `backtests/stec.csv`, the catfile prevailing with a
warning) or, written by another tool, the only catfile with the LoB columns of the peril and its
entity and peril codes in its name. From the previous year inputs,
each step switches one group of inputs to N (0b N-1 recomputed, 0c run settings, 1 deleted
LoBs, 2 frequency, 3 miss factors, 4 PML, 5 threshold, 6 scenarios and custom tables, 7 laws
and custom <-> fitted switches, 8 correlations, 9 new and renamed LoBs = N), with the same random
numbers at every step (addressed by LoB name; a renamed LoB keeps its previous year name until
step 9). A switch that makes a LoB invalid (a mix of the two years, e.g. the N PML
below the N-1 loss at RP2) is deferred to the next step and reported (`YOY-DEFERRED`). A step
without change is not computed (effect exactly 0); a LoB is calibrated once per distinct input;
a step that changes some LoBs copies the simulated losses of the others; step 9 is the N run.
Each step is measured on its catfile: mean, AEP 200, OEP 200 and STEC of the total and of each
LoB, total AEP at RP 10 to 500, diversification benefit. Run in the worker of the peril after
its N outputs: the N outputs are the same with or without year-on-year analysis (YOY-025).
The step table is written in `run.log`.

### `multiline.yoy_outputs`
Year-on-year analysis (docs/yoy.md section 6): writes `<peril>/yoy/yoy.csv` and
`yoy_changes.csv` in the worker of the peril, right after its steps, and builds the content of
the YoY sheet of `result_report.xlsx`, of the Year-on-year tab of `report.html` and of the YoY
sheet of `summary.xlsx`: the waterfall from the published N-1 figure (or the recomputed one when
the previous year outputs are not found) through the method effect and the steps to N, and the
notes to read it (Monte Carlo noise of the LoB figures at steps 1, 8 and 9; frequency of fitted
LoBs). A run without previous year writes none of it (YOY-024).

### `multiline.inputs`
Reads a peril folder into a `RawPeril` (values as read, invalid ones kept as `None` so that
every problem is reported), runs the checks and assembles the validated `PerilInputs`,
keyed and sorted by LoB name. Reads `parameters.xlsx` (sheet Run into `RunSettings`, one
Perils row per peril matched by folder path) and checks the Perils rows against the folders.

### `multiline.csv_files`
Detects separator, decimal mark and encoding, parses numbers with thousands separators.

### `multiline.checks`
One function per family of checks, each issue with a stable code. Cross-peril checks
(event ID range, catfile names) run once all perils are read.

### `multiline.workbooks`
Single list of parameter specifications used to generate `parameters.xlsx` (layout,
drop-down lists, Excel check formulas) and to read it by key (hidden column A of the Run
sheet, hidden key row of the Perils sheet), so rows and columns can be moved or renamed.

### `multiline.referential`
Allowed values and codes, revised for the migration (decisions of 2026-12-20): 12
entities (new codes: AXA Direct Japan ADJ, AXA Direct Korea ADK, AXA XL XL), 19 perils,
zones = countries of the entities + WORLDWIDE + United States, currencies of the entities
+ USD. Entity, zone and currency are free: the lists are suggestions and a value
outside them is used as its own code in the catfile name (spaces and symbols removed). Legacy R
spellings stay accepted (e.g. Health-PA-WC -> Health, Terror -> Terrorism, Euro Member
Countries -> EUR).

### `multiline.frequency`
Poisson or Negative Binomial (method of moments), thinning by the miss factor, smallest
feasible return period, probability generating function and its inverse, ReMetrica
parameters.

### `multiline.distributions`
Severity laws as small immutable classes with vectorised `cdf`, `survival`, `quantile`,
`mean`, `variance`, `upper_bound`, and their parameters in the R and ReMetrica
conventions. Checked value by value against the R functions and against scipy.stats;
the R bugs fixed on the way are listed in [docs/r_bugs.md](docs/r_bugs.md).

### `multiline.oep`
Loss at a return period, `F⁻¹(G⁻¹(1 − 1/RP))` capped by the PML, and return period of a
loss, `1 / (1 − G(F(x)))`, with `G` the generating function of the LoB frequency.

### `multiline.calibration`
Fits the four severity laws of each scenario LoB on its two scenarios (RP1, Loss1) and
(RP2, Loss2), with its thinned frequency, and keeps the law chosen in
`Distributions_LoB.csv`; a custom LoB takes its table. Line-by-line port of
`2-fit_scenarios_poisson.R` and `2-fit_scenarios_negbin.R`: closed forms for the
Lognormal and the Weibull, Newton on the GPD shape (`search_xi`), Nelder-Mead fallbacks
and Pareto RT fit with R's starting points, fitting error
Σ (fitted RP − scenario RP)². The fitting error is shown as in R, but whether a law reproduces the
scenarios is judged on its OEP losses at RP1 and RP2 (the R error is meaningless for a
GPD ending just above Loss2). Checked against R on the test runs (parameters within
1e-12) and on 28,800 fits (`tools/compare_calibration_with_r.py`, no unexplained
difference).

### `multiline.optimize`
Nelder-Mead minimiser, bit-for-bit port of R's `optim` (`nmmin` in R's `optim.c`):
same simplex, moves, stopping rule, evaluation count and convergence code.

### `multiline.simulation`
Port of `3-random_loss_generator.R`: number of events of each simulated year from the
peril frequency, one normal variate per LoB and event correlated by the Gaussian copula
(LoBs correlated at 1 share a variate, singular matrices are factorised through their
eigenvalues), loss = severity quantile capped at the PML, miss factors; annual AEP (sum)
and OEP (largest event) of the total and of each LoB, read with R's quantile type 4. The
scenario backtest compares the simulated OEP of each LoB with its exact OEP at RP1, RP2
and RP 200, with a z-score and a 95 % Monte Carlo band. Each peril has its own random
stream, derived from the fixed seed and its entity, peril, zone and currency codes (R
used the same seed for every peril, BUG-007). Each random number has a fixed address
(year; year, rank of the event in the year, LoB name) and the number of events of a year
is drawn by inversion of the frequency cdf: a change of input moves only what it changes
(common random numbers for the year-on-year steps), and the results do not depend on how
the simulation is split. Several perils are simulated at once, one per processor (one
processor left free, bounded by the memory); the results and run.log do not depend on it
(test SIM-013). Random numbers differ from R's, so the
parity is statistical: checked against the exact model and against R's own simulation
(`tools/compare_simulation_with_r.py`, no unexplained difference).

### `multiline.downsizing`
Port of the downsizing of `3-random_loss_generator.R`: the simulated years are sorted by
total AEP and one in k is kept (k = simulated years / catfile years), renumbered in
simulated order; the catfile holds their events with a loss, numbered from the first
event ID of the peril (an overflow of the ID range is an error), with the LoBs in the
order of the correlation matrix file. STEC = AEP at RP 200 − mean annual loss of the
catfile, on the catfile years of the run (R assumed 50,000, BUG-009); downsizing backtest
of the AEP and OEP of the total and of each LoB. Annual losses add the events of a year
in their order, as R. Identical to R bit for bit on R's own simulations
(`tools/compare_downsizing_with_r.py`).

### `multiline.outputs`
Writes the files of each peril (see the output table above) and `summary.xlsx`. The
ReMetrica catfile is written as R's `write.csv` wrote it (quoted header and model ID,
numbers with 15 significant digits in R's notation): same text as R for the same values.
A custom LoB gets its own table file, referenced by a relative name (BUG-008).
`compute_figures` gathers the AEP / OEP curves, STEC and downsizing backtest of a peril
once (`PerilFigures`), for the output files and the reports.

### `multiline.report`, `multiline.report_html`, `multiline.report_excel`
Replace the R Result Report. `report.py` turns each peril (inputs, calibration, figures,
backtests, issues; a peril in error keeps its issues) into a JSON-ready dictionary: AEP /
OEP at the 24 return periods of the R report and on a log grid for the charts, STEC of
every column, the OEP of every fitted law for the calibration charts, and the limitations
of [docs/limitations.md](docs/limitations.md). `report_html.py` embeds it in one HTML page
drawn by a small script (text only, no external resource, light and dark mode, a print
layout with every tab shown; every chart has a tooltip, keyboard navigation and a table of
its values; amounts of the HTML tables in millions, full amounts in `result_report.xlsx`). `report_excel.py` writes the
short Excel report of each peril (layout of the AXA nuclear model report, native chart).
The reports show the figures of the output files; they compute nothing new.

### `multiline.model`, `multiline.issues`, `multiline.legacy`, `multiline.logs`
Data classes of the inputs; issue collection; legacy folder conversion; logging (console
messages that a Windows console cannot show are written with "?" instead of failing).

### Windows robustness
The entities run the tool on Windows. Run names are made valid folder names, paths longer
than Windows accepts are announced, Excel lock files (`~$...`) are ignored, an output folder
that cannot be created or an unexpected error gives a clear message (the details go to
`run.log`), `main.py` checks the Python version and explains a failed package installation,
and the catfiles use Windows line endings as R wrote them. The whole suite also passes on
Python 3.11, the oldest version supported.
