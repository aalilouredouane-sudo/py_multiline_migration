# Multiline man-made CAT model

The model estimates man-made catastrophe losses per peril with a scenario-based frequency ×
severity approach: per-LoB severities calibrated on two return-period scenarios, Gaussian
copula between LoBs, miss factors, PML cap, simulation of one million years, downsizing to a
50,000-year catfile for ReMetrica, and a year-on-year analysis from the previous year to N.

The tool is run locally by entities **without editing any code**: every setting is read
from the input folder (templates in [../templates](../templates)).

| Document | Content |
|---|---|
| this README | how to run the tool, the input folder, `parameters.xlsx`, the outputs |
| [docs/checks.md](docs/checks.md) | every error and warning code, and what to do |
| [docs/decision_helper.md](docs/decision_helper.md) | which severity law for each LoB: method, study, outputs |
| [docs/yoy.md](docs/yoy.md) | year-on-year analysis: steps, method, outputs |
| [docs/limitations.md](docs/limitations.md) | known limitations of the model (shown in the report) |
| [docs/code.md](docs/code.md) | for the model owner: the code, module by module, and the non-regression test |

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
2. Prepare the input folder ([../templates/README.md](../templates/README.md)): one folder per
   peril with its CSV files, and `parameters.xlsx` at the root, its Run sheet and one row of its
   Perils sheet per peril folder filled until both statuses show ✔.
   To choose the severity law of each scenario LoB (`Distributions_LoB.csv`), run the decision
   helper first: `python main.py path\to\inputs path\to\outputs decision-helper` (no simulation,
   a few seconds; `Distributions_LoB.csv` optional). It shows what each law implies, flags the
   LoBs where the choice matters, and writes a proposed `Distributions_LoB.csv` per peril.
3. Run the tool from a command prompt in the tool folder:
   `python main.py path\to\inputs path\to\outputs calibration`
   (`py main.py ...` if `python` is not found; `python\python.exe main.py ...` with the portable
   Python). The three arguments are required: the input folder, the output folder, and the type
   of run (`calibration`: full run; `decision-helper`: step 2). Each run writes a new folder
   `<run name>_<date>_<time>` in the output folder, so a run never overwrites another;
   `python main.py --help` recalls the usage.
4. The console shows one line per peril at each stage, the warnings and errors, and a summary;
   the detail (each LoB fitted, each scenario backtest, each year-on-year step) is in
   `logs/run.log`. Then open `report.html` in the run folder. Exit code: 0 success, 1 errors in
   the inputs or the outputs (listed in `logs/input_checks.csv`, see
   [docs/checks.md](docs/checks.md)), 2 unexpected error (send `logs/run.log` to the model owner).

## Input folder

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
  tool assigned severities by row position, BUG-001).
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
- **Previous year** (year-on-year analysis, [docs/yoy.md](docs/yoy.md)): the cell "Previous year
  input folder" of the Run sheet gives the input folder of the previous year (current format,
  e.g. the `inputs_snapshot` of the previous run; absolute or relative to the input folder). Its
  perils are matched with those of N by entity and peril (the zone decides between several),
  whatever their folder names; the LoBs by name, a renamed LoB being listed in
  `LoB_mapping_previous_year.csv` of the N peril folder (one row per renamed LoB; a split or a
  merge of LoBs is not handled). The previous year amounts are converted to the amount unit of
  N; the currency must be the same. A problem with the previous year never stops or changes the
  N run: the peril then has no year-on-year analysis and the run ends with exit code 1. A
  previous year folder inside the input folder is not read as perils of N.

## Parameter workbook `parameters.xlsx`

One workbook for the whole run. The sheet Read me explains how to fill it and the peril
folders (files and their columns), the colours and the checks; it is not read by the tool.
Yellow cells are to fill, grey cells are calculated, an example of each value is shown in grey
(sheet Run: column Example; sheet Perils: below each header, whose name gives the unit);
drop-down lists give the allowed values and a live check is shown per setting (sheet Run) and
per peril row (sheet Perils, first problem of the row), ✔ in green and ✖ in red, with a global
status at the top of each sheet. The tool finds the values by their key (hidden column A of
Run, hidden row 5 of Perils): a workbook filled with an earlier template stays readable. The
simulation seed is fixed in the code (identical inputs always give identical results) and is
not a setting.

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

## Outputs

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
| `logs/run.log` | full log of the run: the console messages and the detail, with the time of each message |
| `logs/input_checks.csv` | every error and warning (peril, code, file, location, message, hint) |
| `inputs_snapshot/` | copy of the inputs used |

`<peril>` is the path of the peril folder in the input folder (e.g. `AXA France/Marine`). Every
table of `details/` starts with the columns `entity` and `peril`: filter them in Excel to see one
peril. Every CSV file uses `,` as separator and `.` as decimal mark.

## Frequency and severity of a fitted LoB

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
is usually small ([docs/yoy.md](docs/yoy.md)).
