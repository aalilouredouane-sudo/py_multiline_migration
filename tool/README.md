# Multiline man-made CAT model

The model estimates man-made catastrophe losses per peril with a scenario-based frequency ×
severity approach: per-LoB severities calibrated on two return-period scenarios, Gaussian
copula between LoBs, miss factors, PML cap, simulation of one million years, downsizing to a
50,000-year catfile for ReMetrica, and a year-on-year analysis from the previous year to N.

The tool is run locally by entities **without editing any code**: every setting is read
from the input folder (templates in [../templates](../templates)).

## Folder structure

```
tool/
├── main.py                  # entry point: python main.py <inputs> <outputs> calibration|decision-helper
├── convert_r_inputs.py      # converts the last input folder of the R tool, once (transition year)
├── requirements.txt         # packages: installed at the first run (from packages/ when present)
├── docs/
│   ├── yoy.md               # year-on-year analysis: steps, method, outputs
│   ├── decision_helper.md   # decision helper: which severity law for each LoB, method and study
│   └── limitations.md       # known limitations of the model (shown in the report)
├── tests/
│   ├── test_regression.py   # non-regression test: a previous year and an N run give the frozen results
│   ├── test_decision_helper.py # decision helper: laws, flags, outputs, run without Distributions_LoB.csv
│   ├── test_command_line.py # command line: arguments, run folder in the output folder
│   └── data/                # expected_fingerprints.csv (the inputs are templates/example_inputs)
└── multiline/               # model package, one sub-package per step of the calibration
    ├── run/                 # run of the model
    │   ├── orchestration.py #   inputs, calibration, perils, outputs, reports (run())
    │   ├── peril.py         #   one peril: simulation, backtest, downsizing, outputs, year-on-year steps
    │   └── parallel.py      #   perils in parallel (worker processes, memory, replay of the logs)
    ├── common/              # shared building blocks
    │   ├── model.py         #   data model of the inputs
    │   ├── referential.py   #   allowed entities, perils, zones, currencies and their codes
    │   ├── issues.py        #   collection of input problems
    │   ├── layout.py        #   names of the files and folders of a run folder
    │   └── logs.py          #   console + run.log logging
    ├── inputs/              # step 1: inputs
    │   ├── parameters.py    #   parameters.xlsx: specifications, generation, reading
    │   ├── reading.py       #   reading of the input folder
    │   ├── csv_format.py    #   CSV reading with automatic format detection
    │   ├── checks.py        #   input consistency checks
    │   └── legacy.py        #   conversion of an R input folder (convert_r_inputs.py)
    ├── frequency/           # step 2: frequency
    │   └── laws.py          #   Poisson / Negative Binomial, miss factors
    ├── severity/            # step 3: severity
    │   ├── laws.py          #   Lognormal, Weibull, GPD, Pareto RT, custom table
    │   ├── fitting.py       #   laws fitted on the two scenarios of each LoB
    │   ├── optimizer.py     #   Nelder-Mead minimiser (exact port of R's optim)
    │   └── oep.py           #   OEP curve of a LoB: loss at a return period and back
    ├── simulation/          # step 4: simulation
    │   ├── random_streams.py #  random numbers at fixed addresses, events per year
    │   ├── copula.py        #   Gaussian copula (factor of the correlation matrix)
    │   ├── losses.py        #   event losses, annual AEP / OEP, simulated curves
    │   └── backtest.py      #   scenario backtest
    ├── downsizing/          # step 5: downsizing
    │   ├── catfile.py       #   kept years, ReMetrica catfile
    │   └── backtest.py      #   downsizing backtest, STEC
    ├── reporting/           # step 6: outputs and reports
    │   ├── tables.py        #   catfiles and tables of details/
    │   ├── summary.py       #   summary.xlsx
    │   ├── content.py       #   content of the reports (one plain dictionary per peril)
    │   ├── html.py          #   report.html (self-contained, interactive charts)
    │   ├── assets/          #   page, style sheet and scripts (common.js shared, report.js, decision_helper.js)
    │   ├── excel.py         #   result_report.xlsx of each peril
    │   ├── yoy_tables.py    #   year-on-year tables, waterfall, report content
    │   └── reports.py       #   writing of every report of the run
    ├── yoy/                 # year-on-year analysis (docs/yoy.md)
    │   ├── previous_year.py #   inputs of the previous year
    │   └── steps.py         #   step engine (steps 0a to 9)
    └── decision/            # decision helper (docs/decision_helper.md)
        ├── analysis.py      #   what each law implies, spread, flags, law proposed
        ├── outputs.py       #   page, workbook, tables, proposed Distributions_LoB.csv
        └── run.py           #   the decision helper run (no simulation)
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
  `AXA France/Marine` and `AXA UK/Marine` (see `templates/example_inputs`). An
  entity can also keep its own input folder and `parameters.xlsx` and run alone. The
  report of a run with several entities groups the perils by entity.
- **Input folder of the R tool**: not read by the tool. Convert it once to the current format
  with `python tool/convert_r_inputs.py <R_input_folder> <new_folder>` (transition year: the last
  R input folder becomes the previous year of the first year-on-year analysis and the base of the
  first Python inputs). A folder without `parameters.xlsx` stops the run (`CHK-RUN-SETTINGS`).
- **Previous year (year-on-year analysis, in development, docs/yoy.md)**: the cell
  "Previous year input folder" of the Run sheet gives the input folder of the previous year
  (current format, e.g. the `inputs_snapshot` of the previous run; absolute or relative to the
  input folder; the last R input folder is converted once with `tool/convert_r_inputs.py`). Its perils are matched with those of N by entity and peril
  (the zone decides between several), whatever their folder names; the LoBs by name, a LoB
  renamed between the two years being listed in `LoB_mapping_previous_year.csv` of the N peril
  folder (one row per renamed LoB; a split or a merge of LoBs is not handled; keep the names
  from one year to the next whenever possible). The previous
  year amounts are converted to the amount unit of N; the currency must be the same. A problem
  with the previous year never stops or changes the N run: the peril then has no
  year-on-year analysis and the run ends with exit code 1. A previous year folder inside the
  input folder is not read as perils of N.

### Parameter workbook `parameters.xlsx`

One workbook for the whole run. The sheet Read me explains how to fill it and the peril
folders (files and their columns), the colours and the checks; it is not read by the tool.
Yellow cells are to fill, grey cells are calculated, an example of each value is shown in grey
(sheet Run: column Example; sheet Perils: below each header, whose name gives the unit);
drop-down lists give the allowed values and a live check is shown per setting (sheet Run) and
per peril row (sheet Perils, first problem of the row), ✔ in green and ✖ in red, with a global
status at the top of each sheet. The tool finds the values by their key (hidden column A of
Run, hidden row 5 of Perils): a workbook filled with an earlier template stays readable. The simulation seed is fixed in the code (identical inputs
always give identical results) and is not a setting.

| Sheet | Section / column | Parameters |
|---|---|---|
| Run | Run | run name (start of the name of the run folder; the output folder is given in the command) |
| | Simulation | simulated years (1,000,000), catfile years (50,000; must divide the simulated years) |
| | Outputs | full-size catfile (output CSV files: always `,` separator and `.` decimal) |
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
| `CHK-RUN-SETTINGS` | `parameters.xlsx` present, valid run settings |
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
| `YOY-PUBLISHED` (warning) | published figures of the previous year (step 0a): no output folder, catfile not found or several, catfile unreadable, report (`details/stec.csv`) different from the catfile (the catfile is used) |
| `YOY-DEFERRED`, `YOY-CHECK` (warnings), `YOY-STEPS` (error) | a switch deferred to the next step (invalid mix of the two years); step 8 different from the N run (internal check); steps of a peril not done |
| `YOY-TARGET-YEAR` (warning) | previous year target year not before N (the target year only names the files: a wrong folder?) |

The run ends with the list of the year-on-year errors and their reasons.

A decision helper run (type `decision-helper`) adds its flags, warnings located on the LoB
([docs/decision_helper.md](docs/decision_helper.md) section 6):

| Code | Flag |
|---|---|
| `DH-LAW-MATTERS` | the Lognormal, Weibull and GPD differ by more than 10 % at RP 200: the choice of law changes the result |
| `DH-GPD-HEAVY`, `DH-GPD-BOUNDED` | the GPD through the scenarios has an infinite mean (ξ ≥ 1) or ends below the PML (ξ < 0): review the scenarios |
| `DH-PML-REACHED` | the proposed law or the current law reaches the PML at or before RP 200 |
| `DH-NO-PROPOSAL` | the Lognormal does not reproduce the scenarios: no law proposed |
| `DH-CURRENT-LAW` | `Distributions_LoB.csv` has an unknown law or misses a LoB (in this run its problems are warnings) |

Each calibrated peril is then simulated; the log shows, per LoB and scenario return
period, the simulated loss, the scenario and the 95 % Monte Carlo band:

| Code | Check |
|---|---|
| `SIM-PRECISION` (warning) | the 95 % band of a simulated scenario loss is wider than ±10 %: increase the number of simulated years |

## User guide

1. Python and its packages (numpy, scipy, pandas, openpyxl), one of three ways:
   - **Python installed, internet reachable by pip**: nothing to do; the missing packages are
     installed at the first run.
   - **Python installed, no internet for pip** (proxy, firewall): unzip
     `multiline_packages_py3XX.zip` of your Python version (`python --version`: 3.12 → `py312`)
     in the tool folder, the folder of `main.py`. It creates the folder `packages`; the first run
     installs the packages from it, without internet. A folder made for another Python version
     stops the run with the name of the right zip.
   - **No Python, or no right to install one**: unzip `multiline_portable_python_<version>.zip`
     in the tool folder. It creates the folder `python`, with Python and the packages already
     installed; run the tool with `python\python.exe` instead of `python` (step 3). Nothing is
     installed on the PC.

   To unzip in the tool folder: right-click the zip, *Extract All...*, and choose the tool folder
   as destination (by default Windows proposes a new folder named after the zip). Python 3.11 or
   later is needed (from python.org; its installer also installs the `py` launcher). The zips
   are provided by the model owner with the tool. If the installation still fails, the message
   gives the command to type once; or ask your IT support.
2. Prepare the input folder: one folder per peril with its CSV files, and
   `templates/parameters.xlsx` (folder `templates` next to `tool`) copied to the root. Fill its Run sheet and one row of the
   Perils sheet per peril folder, until both statuses show ✔.
   To choose the severity law of each scenario LoB (`Distributions_LoB.csv`), run the decision
   helper first: `python main.py path\to\inputs path\to\outputs decision-helper` (no simulation, a few
   seconds; `Distributions_LoB.csv` optional). It shows what each law implies, flags the LoBs where
   the choice matters, and writes a proposed `Distributions_LoB.csv` per peril
   ([docs/decision_helper.md](docs/decision_helper.md)).
3. Run the tool from a command prompt in the tool folder:
   `python main.py path\to\inputs path\to\outputs calibration`
   (`py main.py ...` on Windows if `python` is not found; `python\python.exe main.py ...` with
   the portable Python). The three arguments are required:
   the input folder, the output folder, and the type of run (`calibration`: full run;
   `decision-helper`: step 2). Each run writes a new folder `<run name>_<date>_<time>` in the
   output folder, so a run never overwrites another; `python main.py --help` recalls the usage.
4. Read the summary printed at the end, then open `report.html` in the output folder.
   Exit code: 0 success, 1 errors in the inputs or the outputs (reported in the log and
   `logs/input_checks.csv`), 2 unexpected error (send `logs/run.log` to the model owner).
   Details are in the output folder:

```
<run name>_<date>_<time>/
├── report.html                  report of the run: open it first
├── reports/<entity>.html        runs of several entities: one report per entity
├── summary.xlsx                 one row per peril, STEC of every LoB, every issue (+ YoY)
├── catfiles/                    every ReMetrica catfile of the run, ready to load
├── details/                     technical tables (one file per kind, every peril) and one folder per peril
├── logs/                        run.log, input_checks.csv
└── inputs_snapshot/             copy of the inputs used
```

| Output | Content |
|---|---|
| `report.html` | report of the run, opens offline in any browser: overview with one card per peril (status, STEC, AEP / OEP 200, small AEP curve; grouped by entity when the run holds several entities), then per peril the key figures and four tabs: Results (AEP / OEP charts of the catfile and the full simulation), Calibration of every LoB, Backtests (targets against the 95 % band), Inputs and, with a previous year, Year-on-year (waterfall N-1 → N of any column and figure, figures of every step, what changed); checks, model limitations and run settings |
| `reports/<entity>.html` | when the run holds several entities: the same report restricted to the perils of one entity (with the run issues), one file per entity, to read or send without the others |
| `summary.xlsx` | one row per peril (status, frequency, events, catfile, STEC), STEC of every LoB, every error and warning; with a previous year, sheet YoY (one row per peril: N-1 published STEC, method effect, effect of each step, N STEC) |
| `catfiles/` | the ReMetrica catfile of every peril, `<year>_<entity>_<peril>_XX_<currency>_<zone>.csv` (same format as the R tool) |
| `details/<peril>/result_report.xlsx` | short result report of the peril (replaces the R Result Report): key figures in millions, results by column, return periods with chart, inputs, calibration, backtests, checks; chart data in sheet Data; with a previous year, sheet YoY (waterfall from N-1 to N of the line of business (or Total) and figure chosen in two drop-down lists; STEC, mean annual loss, AEP 200 or OEP 200; figures of every step, STEC of every LoB by step, what changed) and sheet YoY data (its source); the waterfall is made of formulas that Excel computes on opening |
| `details/<peril>/` (optional) | full-size catfile (every simulated year), if asked in the Run sheet |
| `details/calibration_frequency.csv` | frequency law of each peril: distribution, mean, variance, Negative Binomial r and p |
| `details/calibration_severity.csv` | law of each LoB and its ReMetrica parameters (up to 3 name / value pairs; a custom LoB points to its table) |
| `details/calibration_fits.csv` | every law tried for each LoB: used or not (the law of Distributions_LoB.csv), status, method, fitting error, rank, message |
| `details/calibration_custom_tables.csv` | percentile tables of the custom LoBs |
| `details/backtest_scenarios.csv` | simulated against scenario losses, with the 95 % Monte Carlo band |
| `details/backtest_correlations.csv` | simulated against input correlation of each pair of LoBs |
| `details/backtest_downsizing.csv` | full simulation against catfile, statistic by statistic (mean, standard deviation, AEP / OEP at each return period) |
| `details/curves.csv` | AEP and OEP of the full simulation and of the catfile for the total and each LoB, at the return periods of the charts: about 130 from 1 to 2,000 (log spaced, RP 5, 10, 20, 50, 100, 200, 500, 1,000 and 2,000 included) |
| `details/stec.csv` | mean, AEP 200 and STEC of the total and each LoB, catfile and full simulation |
| `details/yoy.csv`, `details/yoy_changes.csv` | with a previous year: one row per step and column (mean, AEP 200, OEP 200, STEC and their effects; total AEP at RP 5 to 2,000, diversification benefit, time), and what changed at each step, LoB by LoB, N-1 and N values, deferrals |
| `logs/run.log` | full log of the run |
| `logs/input_checks.csv` | every error and warning (peril, code, file, location, message, hint) |
| `inputs_snapshot/` | copy of the inputs used |

`<peril>` is the path of the peril folder in the input folder (e.g. `AXA France/Marine`). Every
table of `details/` starts with the columns `entity` and `peril`: filter them in Excel to see one
peril. Every CSV file uses `,` as separator and `.` as decimal mark.

### Non-regression test

After any change of the code, check that the results did not move (about 10 seconds):

```
cd tool
python -m unittest discover tests -v
```

The test runs a small previous year and N (4 perils of 4 entities, scenario and custom LoBs,
every kind of year-on-year change, a renamed LoB; 100,000 simulated years, 10,000 catfile years)
from `templates/example_inputs` (run sheet replaced by these smaller settings), then compares a fingerprint of every output CSV file (per numeric column:
count, sum, min, max; per text column: a hash of its values) with
`tests/data/expected_fingerprints.csv`, numbers within a relative 1e-9. When a change of the
results is intended and explained, freeze the new results with
`python tests/test_regression.py --update` and commit the new file with the change. The full
validation of the migration (tests against the R tool, evidence by phase) is in
the validation archive (GitHub Release `validation-2026-12-23` of the repository).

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

## Code description

The paths `validation/...` cited below are those of the validation archive (GitHub Release `validation-2026-12-23` of the repository).

One sub-package per step of the calibration (`inputs`, `frequency`, `severity`, `simulation`,
`downsizing`, `reporting`), `yoy` for the year-on-year analysis and `common` for what every step
uses; `run` drives them. The imports go one way only, without cycle: `common` ← `frequency` ←
`inputs`, `severity` ← `simulation` ← `downsizing` ← `yoy` ← `reporting` ← `run` (a package
imports only packages on its left).

### `multiline.run`
Reads `parameters.xlsx` and the run settings, finds the peril folders (any folder holding
`Multiline_miss_factors.csv`), copies the inputs to the output
folder, reads and checks every peril, calibrates, simulates, downsizes and writes the
outputs of the perils in parallel (one worker process per peril; a simulation is released once
written, `parallel.py`; one peril: `peril.py`; the whole run: `orchestration.py`), then writes
`input_checks.csv`, `summary.xlsx`, the reports and the summary. A report that cannot be
written is logged as an error and never stops the run. Returns a
process exit code; errors are logged, never raised to the user.

### `multiline.common`
`model.py`: data classes of the inputs. `issues.py`: issue collection. `layout.py`: names of the
files and folders of a run folder, in one place. `logs.py`: logging (console messages that a
Windows console cannot show are written with "?" instead of failing).

`referential.py`: Allowed values and codes, revised for the migration (decisions of 2026-12-20): 12
entities (new codes: AXA Direct Japan ADJ, AXA Direct Korea ADK, AXA XL XL), 19 perils,
zones = countries of the entities + WORLDWIDE + United States, currencies of the entities
+ USD. Entity, zone and currency are free: the lists are suggestions and a value
outside them is used as its own code in the catfile name (spaces and symbols removed). Legacy R
spellings stay accepted (e.g. Health-PA-WC -> Health, Terror -> Terrorism, Euro Member
Countries -> EUR).

### `multiline.inputs`
`reading.py`: Reads a peril folder into a `RawPeril` (values as read, invalid ones kept as `None` so that
every problem is reported), runs the checks and assembles the validated `PerilInputs`,
keyed and sorted by LoB name. Reads `parameters.xlsx` (sheet Run into `RunSettings`, one
Perils row per peril matched by folder path) and checks the Perils rows against the folders.

`csv_format.py`: Detects separator, decimal mark and encoding, parses numbers with thousands separators.

`checks.py`: One function per family of checks, each issue with a stable code. Cross-peril checks
(event ID range, catfile names) run once all perils are read.

`parameters.py`: Single list of parameter specifications used to generate `parameters.xlsx` (layout,
drop-down lists, Excel check formulas) and to read it by key (hidden column A of the Run
sheet, hidden key row of the Perils sheet), so rows and columns can be moved or renamed.

`legacy.py`: conversion of a legacy (R) input folder, used by `convert_r_inputs.py`.

### `multiline.frequency`
`laws.py`: Poisson or Negative Binomial (method of moments), thinning by the miss factor, smallest
feasible return period, probability generating function and its inverse, ReMetrica
parameters.

### `multiline.severity`
`laws.py`: Severity laws as small immutable classes with vectorised `cdf`, `survival`, `quantile`,
`mean`, `variance`, `upper_bound`, and their parameters in the R and ReMetrica
conventions. Checked value by value against the R functions and against scipy.stats;
the R bugs fixed on the way are listed in `validation/docs/r_bugs.md` of the validation archive.

`oep.py`: Loss at a return period, `F⁻¹(G⁻¹(1 − 1/RP))` capped by the PML, and return period of a
loss, `1 / (1 − G(F(x)))`, with `G` the generating function of the LoB frequency.

`fitting.py`: Fits the four severity laws of each scenario LoB on its two scenarios (RP1, Loss1) and
(RP2, Loss2), with its thinned frequency, and keeps the law chosen in
`Distributions_LoB.csv`; a custom LoB takes its table. Line-by-line port of
`2-fit_scenarios_poisson.R` and `2-fit_scenarios_negbin.R`: closed forms for the
Lognormal and the Weibull, Newton on the GPD shape (`search_xi`), Nelder-Mead fallbacks
and Pareto RT fit with R's starting points, fitting error
Σ (fitted RP − scenario RP)². The fitting error is shown as in R, but whether a law reproduces the
scenarios is judged on its OEP losses at RP1 and RP2 (the R error is meaningless for a
GPD ending just above Loss2). Checked against R on the test runs (parameters within
1e-12) and on 28,800 fits (`validation/parity/compare_calibration_with_r.py`, no unexplained
difference).

`optimizer.py`: Nelder-Mead minimiser, bit-for-bit port of R's `optim` (`nmmin` in R's `optim.c`):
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
(`validation/parity/compare_simulation_with_r.py`, no unexplained difference).

### `multiline.downsizing`
Port of the downsizing of `3-random_loss_generator.R`: the simulated years are sorted by
total AEP and one in k is kept (k = simulated years / catfile years), renumbered in
simulated order; the catfile holds their events with a loss, numbered from the first
event ID of the peril (an overflow of the ID range is an error), with the LoBs in the
order of the correlation matrix file. STEC = AEP at RP 200 − mean annual loss of the
catfile, on the catfile years of the run (R assumed 50,000, BUG-009); downsizing backtest
of the AEP and OEP of the total and of each LoB. Annual losses add the events of a year
in their order, as R. Identical to R bit for bit on R's own simulations
(`validation/parity/compare_downsizing_with_r.py`).

### `multiline.reporting`
`tables.py`, `summary.py`: Writes the files of each peril (see the output table above) and `summary.xlsx`. The
ReMetrica catfile is written as R's `write.csv` wrote it (quoted header and model ID,
numbers with 15 significant digits in R's notation): same text as R for the same values.
The worker of each peril writes its catfile (and its optional full-size catfile) and
returns the rows of its tables; the tables of `details/` are written once for the whole run, the
perils in their order (`write_run_tables`). The custom tables are in their own table (BUG-008).
`compute_figures` gathers the AEP / OEP curves, STEC and downsizing backtest of a peril
once (`PerilFigures`), for the output files and the reports.

`content.py`, `html.py`, `excel.py`, `reports.py`: Replace the R Result Report. `content.py` turns each peril (inputs, calibration, figures,
backtests, issues; a peril in error keeps its issues) into a JSON-ready dictionary: AEP /
OEP at the 24 return periods of the R report and on a log grid for the charts, STEC of
every column, the OEP of every fitted law for the calibration charts, and the limitations
of [docs/limitations.md](docs/limitations.md). `html.py` embeds it in one HTML page
(`assets/report.html`, with `report.css` and `report.js` inlined: one self-contained file)
drawn by a small script (text only, no external resource, light and dark mode, a print
layout with every tab shown; every chart has a tooltip, keyboard navigation and a table of
its values; amounts of the HTML tables in millions, full amounts in `result_report.xlsx`). `excel.py` writes the
short Excel report of each peril (layout of the AXA nuclear model report, native chart).
The reports show the figures of the output files; they compute nothing new.

`assets/common.js` holds what the pages share (DOM helpers, number formats, the line chart with
its tooltip); `template(script)` inlines it before the script of the page (`report.js`, or
`decision_helper.js` for the decision helper).

`yoy_tables.py`: Year-on-year analysis (docs/yoy.md section 6): gives the rows of `details/yoy.csv`
and `details/yoy_changes.csv` in the worker of the peril, right after its steps, and builds the content of
the YoY sheet of `result_report.xlsx`, of the Year-on-year tab of `report.html` and of the YoY
sheet of `summary.xlsx`: the waterfall from the published N-1 figure (or the recomputed one when
the previous year outputs are not found) through the method effect and the steps to N, and the
notes to read it (Monte Carlo noise of the LoB figures at steps 1, 8 and 9; frequency of fitted
LoBs). A run without previous year writes none of it (YOY-024).

### `multiline.yoy`
`previous_year.py`: Year-on-year analysis (docs/yoy.md): reads the previous year folder with the
readers and checks of `multiline.inputs` (current format only: no R-specific code), matches its perils with those of N (entity and
peril codes, then zone), applies the renames of `LoB_mapping_previous_year.csv`, converts the
amounts to the unit of N and checks the currency. Returns, per N peril, the previous year
inputs under the N LoB names with the run settings of the previous year (step 0b). Its
problems go to their own logs, never to the N perils (tests YOY-001 to YOY-008).

`steps.py`: Year-on-year analysis (docs/yoy.md): the step engine. Step 0a gives the
figures published last year, read in the catfile of the previous year run: in its output folder
(`catfiles/`, checked against its `details/stec.csv`, the catfile prevailing with a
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
LoB, total AEP at RP 5, 10, 20, 50, 100, 200, 500, 1,000 and 2,000, diversification benefit. Run in the worker of the peril after
its N outputs: the N outputs are the same with or without year-on-year analysis (YOY-025).
The step table is written in `run.log`.

### `multiline.decision`
Decision helper ([docs/decision_helper.md](docs/decision_helper.md)), run by
`python main.py <inputs> <outputs> decision-helper` (`run(..., mode="decision-helper")`). The inputs
are read as for the model (`load_perils(..., default_law=...)`: `Distributions_LoB.csv` optional,
its laws kept as the current choice), then `analysis.py` fits the four laws on every scenario LoB
(`multiline.severity.fitting.fit_law`) and gives, per law, whether it reproduces the scenarios,
the mean event loss capped at the PML, the mean annual loss, the exact OEP at the report return
periods, the return period at which the PML is reached and the GPD shape; per LoB, the spread of
the three two-parameter laws at RP 200 and 1000, the flags (`DH-*`) and the law proposed
(`DEFAULT_LAW`, the Lognormal). `outputs.py` writes `decision_helper.html` (same page and style
as `report.html`), `decision_helper.xlsx`, the two tables of `details/` and the proposed
`Distributions_LoB.csv` of each peril; `run.py` drives it. No simulation, nothing random: a
few seconds for a whole input folder. `decision` uses `run` (the writing of `input_checks.csv`);
`run` imports `decision` only when the mode is asked.

### Windows robustness
The entities run the tool on Windows. Run names are made valid folder names, paths longer
than Windows accepts are announced, Excel lock files (`~$...`) are ignored, an output folder
that cannot be created or an unexpected error gives a clear message (the details go to
`run.log`), `main.py` checks the Python version and explains a failed package installation,
and the catfiles use Windows line endings as R wrote them. The whole suite also passes on
Python 3.11, the oldest version supported.
