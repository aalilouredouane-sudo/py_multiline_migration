# Code description

For the model owner: how the package is organised, what each module does, and how to check
that a change of the code did not move the results. The validation of the migration (tests
against the R tool, list of the R bugs `BUG-xxx`, parity scripts `validation/parity/...`) is in
the validation archive (GitHub Release `validation-2026-12-23` of the repository).

## Package layout

```
tool/
├── main.py                  # entry point: python main.py <inputs> <outputs> calibration|decision-helper
├── convert_r_inputs.py      # converts the last input folder of the R tool, once (transition year)
├── requirements.txt         # packages: installed at the first run (from packages/ when present)
├── docs/                    # this file, checks, year-on-year, decision helper, limitations
├── tests/
│   ├── test_regression.py   # non-regression test: a previous year and an N run give the frozen results
│   ├── test_decision_helper.py # decision helper: laws, flags, outputs, run without Distributions_LoB.csv
│   ├── test_command_line.py # command line: arguments, run folder, offline package installation
│   └── data/                # expected_fingerprints.csv (the inputs are templates/example_inputs)
└── multiline/               # model package, one sub-package per step of the calibration
    ├── run/                 # run of the model
    │   ├── orchestration.py #   inputs, calibration, perils, outputs, reports (run())
    │   ├── peril.py         #   one peril: simulation, backtest, downsizing, outputs, year-on-year steps
    │   └── parallel.py      #   perils in parallel (worker processes, memory, replay of the logs)
    ├── common/              # shared building blocks
    │   ├── model.py         #   data model of the inputs, fixed seed, report return periods
    │   ├── referential.py   #   allowed entities, perils, zones, currencies and their codes
    │   ├── issues.py        #   collection of errors and warnings
    │   ├── layout.py        #   names of the input files and of the files and folders of a run folder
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
    ├── yoy/                 # year-on-year analysis (yoy.md)
    │   ├── previous_year.py #   inputs of the previous year
    │   └── steps.py         #   step engine (steps 0a to 9)
    └── decision/            # decision helper (decision_helper.md)
        ├── analysis.py      #   what each law implies, spread, flags, law proposed
        ├── outputs.py       #   page, workbook, tables, proposed Distributions_LoB.csv
        └── run.py           #   the decision helper run (no simulation)
```

The imports go one way only, without cycle: `common` ← `frequency` ← `inputs`, `severity` ←
`simulation` ← `downsizing` ← `yoy` ← `reporting` ← `run` (a package imports only packages on its
left). `decision` uses `run` (the writing of `input_checks.csv`); `run` imports `decision` only
when a decision helper run is asked.

## Logging

The console shows the progress only: for each stage (reading, calibration, simulation) one line
per peril (the simulation line gives its STEC, AEP 200 and mean annual loss), one line per
year-on-year analysis (STEC of the previous year and of N), the warnings and errors (with their
level in front) and the summary. `logs/run.log` holds the same messages and the detail, with
the time of each message: every LoB described and fitted, the scenario backtest, the step table of
the year-on-year analysis. The worker processes send their messages to the main process, which
writes them in the order of the perils: the console and `run.log` do not depend on how many
perils run at once.

## Modules

### `multiline.run`
Reads `parameters.xlsx` and the run settings, finds the peril folders (any folder holding
`Multiline_miss_factors.csv`), copies the inputs to the output folder, reads and checks every
peril, calibrates, simulates, downsizes and writes the outputs of the perils in parallel (one
worker process per peril; a simulation is released once written, `parallel.py`; one peril:
`peril.py`; the whole run: `orchestration.py`), then writes `input_checks.csv`, `summary.xlsx`,
the reports and the summary. A report that cannot be written is logged as an error and never
stops the run. Returns a process exit code; errors are logged, never raised to the user.

### `multiline.common`
`model.py`: data classes of the inputs, the fixed seed and the return periods of the reports.
`issues.py`: collection of errors and warnings. `layout.py`: names of the input files and of the
files and folders of a run folder, in one place. `logs.py`: logging (see above; console messages
that a Windows console cannot show are written with "?" instead of failing).

`referential.py`: allowed values and codes, revised for the migration: 12 entities (new codes:
AXA Direct Japan ADJ, AXA Direct Korea ADK, AXA XL XL), 19 perils, zones = countries of the
entities + WORLDWIDE + United States, currencies of the entities + USD. Entity, zone and currency
are free: the lists are suggestions and a value outside them is used as its own code in the
catfile name (spaces and symbols removed). Legacy R spellings stay accepted (e.g. Health-PA-WC ->
Health, Terror -> Terrorism, Euro Member Countries -> EUR).

### `multiline.inputs`
`reading.py`: reads a peril folder into a `RawPeril` (values as read, invalid ones kept as `None`
so that every problem is reported), runs the checks and assembles the validated `PerilInputs`,
keyed and sorted by LoB name. Reads `parameters.xlsx` (sheet Run into `RunSettings`, one Perils
row per peril matched by folder path) and checks the Perils rows against the folders.

`csv_format.py`: detects separator, decimal mark and encoding, parses numbers with thousands
separators.

`checks.py`: one function per family of checks, each issue with a stable code
([checks.md](checks.md)). Cross-peril checks (event ID range, catfile names) run once all perils
are read.

`parameters.py`: single list of parameter specifications used to generate `parameters.xlsx`
(layout, drop-down lists, Excel check formulas) and to read it by key (hidden column A of the Run
sheet, hidden key row of the Perils sheet), so rows and columns can be moved or renamed.
`templates/make_templates.py` regenerates the blank workbook from it.

`legacy.py`: conversion of a legacy (R) input folder, used by `convert_r_inputs.py`.

### `multiline.frequency`
`laws.py`: Poisson or Negative Binomial (method of moments), thinning by the miss factor, smallest
feasible return period, probability generating function and its inverse, ReMetrica parameters.

### `multiline.severity`
`laws.py`: severity laws as small immutable classes with vectorised `cdf`, `survival`, `quantile`,
`mean`, `variance`, `upper_bound`, and their parameters in the R and ReMetrica conventions.
Checked value by value against the R functions and against scipy.stats.

`oep.py`: loss at a return period, `F⁻¹(G⁻¹(1 − 1/RP))` capped by the PML, and return period of a
loss, `1 / (1 − G(F(x)))`, with `G` the generating function of the LoB frequency.

`fitting.py`: fits the four severity laws of each scenario LoB on its two scenarios (RP1, Loss1)
and (RP2, Loss2), with its thinned frequency, and keeps the law chosen in `Distributions_LoB.csv`;
a custom LoB takes its table. Line-by-line port of `2-fit_scenarios_poisson.R` and
`2-fit_scenarios_negbin.R`: closed forms for the Lognormal and the Weibull, Newton on the GPD
shape (`search_xi`), Nelder-Mead fallbacks and Pareto RT fit with R's starting points, fitting
error Σ (fitted RP − scenario RP)². The fitting error is shown as in R, but whether a law
reproduces the scenarios is judged on its OEP losses at RP1 and RP2 (the R error is meaningless
for a GPD ending just above Loss2). Checked against R on the test runs (parameters within 1e-12)
and on 28,800 fits (`validation/parity/compare_calibration_with_r.py`, no unexplained difference).

`optimizer.py`: Nelder-Mead minimiser, bit-for-bit port of R's `optim` (`nmmin` in R's
`optim.c`): same simplex, moves, stopping rule, evaluation count and convergence code.

### `multiline.simulation`
Port of `3-random_loss_generator.R`: number of events of each simulated year from the peril
frequency, one normal variate per LoB and event correlated by the Gaussian copula (LoBs
correlated at 1 share a variate, singular matrices are factorised through their eigenvalues),
loss = severity quantile capped at the PML, miss factors; annual AEP (sum) and OEP (largest event)
of the total and of each LoB, read with R's quantile type 4. The scenario backtest compares the
simulated OEP of each LoB with its exact OEP at RP1, RP2 and RP 200, with a z-score and a 95 %
Monte Carlo band.

Each peril has its own random stream, derived from the fixed seed and its entity, peril, zone and
currency codes (R used the same seed for every peril, BUG-007). Each random number has a fixed
address (year; year, rank of the event in the year, LoB name) and the number of events of a year
is drawn by inversion of the frequency cdf: a change of input moves only what it changes (common
random numbers for the year-on-year steps), and the results do not depend on how the simulation
is split. Several perils are simulated at once, one per processor (one processor left free,
bounded by the memory); the results and `run.log` do not depend on it. Random numbers differ from
R's, so the parity is statistical: checked against the exact model and against R's own simulation
(`validation/parity/compare_simulation_with_r.py`, no unexplained difference).

### `multiline.downsizing`
Port of the downsizing of `3-random_loss_generator.R`: the simulated years are sorted by total AEP
and one in k is kept (k = simulated years / catfile years), renumbered in simulated order; the
catfile holds their events with a loss, numbered from the first event ID of the peril (an
overflow of the ID range is an error), with the LoBs in the order of the correlation matrix file.
STEC = AEP at RP 200 − mean annual loss of the catfile, on the catfile years of the run (R assumed
50,000, BUG-009); downsizing backtest of the AEP and OEP of the total and of each LoB. Annual
losses add the events of a year in their order, as R. Identical to R bit for bit on R's own
simulations (`validation/parity/compare_downsizing_with_r.py`).

### `multiline.reporting`
`tables.py`, `summary.py`: write the files of each peril and `summary.xlsx`. The ReMetrica
catfile is written as R's `write.csv` wrote it (quoted header and model ID, numbers with 15
significant digits in R's notation): same text as R for the same values. The worker of each peril
writes its catfile (and its optional full-size catfile) and returns the rows of its tables; the
tables of `details/` are written once for the whole run, the perils in their order
(`write_run_tables`). The custom tables are in their own table (BUG-008). `compute_figures`
gathers the AEP / OEP curves, STEC and downsizing backtest of a peril once (`PerilFigures`), for
the output files and the reports.

`content.py`, `html.py`, `excel.py`, `reports.py`: replace the R Result Report. `content.py` turns
each peril (inputs, calibration, figures, backtests, issues; a peril in error keeps its issues)
into a JSON-ready dictionary: AEP / OEP at the 24 return periods of the R report and on a log grid
for the charts, STEC of every column, the OEP of every fitted law for the calibration charts, and
the limitations of [limitations.md](limitations.md). `html.py` embeds it in one HTML page
(`assets/report.html`, with `report.css` and `report.js` inlined: one self-contained file) drawn
by a small script (text only, no external resource, light and dark mode, a print layout with
every tab shown; every chart has a tooltip, keyboard navigation and a table of its values; amounts
of the HTML tables in millions, full amounts in `result_report.xlsx`). `excel.py` writes the short
Excel report of each peril (layout of the AXA nuclear model report, native chart). The reports
show the figures of the output files; they compute nothing new.

`assets/common.js` holds what the pages share (DOM helpers, number formats, the line chart with
its tooltip); `template(script)` inlines it before the script of the page (`report.js`, or
`decision_helper.js` for the decision helper).

`yoy_tables.py`: outputs of the year-on-year analysis ([yoy.md](yoy.md) section 6): the rows of
`details/yoy.csv` and `details/yoy_changes.csv`, built in the worker of the peril right after its
steps, and the content of the YoY sheet of `result_report.xlsx`, of the Year-on-year tab of
`report.html` and of the YoY sheet of `summary.xlsx`: the waterfall from the published N-1 figure
(or the recomputed one when the previous year outputs are not found) through the method effect
and the steps to N, and the notes to read it (Monte Carlo noise of the LoB figures at steps 1, 8
and 9; frequency of fitted LoBs). A run without previous year writes none of it.

### `multiline.yoy`
`previous_year.py`: reads the previous year folder with the readers and checks of
`multiline.inputs` (current format only: no R-specific code), matches its perils with those of N
(entity and peril codes, then zone), applies the renames of `LoB_mapping_previous_year.csv`,
converts the amounts to the unit of N and checks the currency. Returns, per N peril, the previous
year inputs under the N LoB names with the run settings of the previous year (step 0b). Its
problems go to their own logs, never to the N perils.

`steps.py`: the step engine ([yoy.md](yoy.md) sections 3 to 7). Step 0a gives the figures
published last year, read in the catfile of the previous year run: in its output folder
(`catfiles/`, checked against its `details/stec.csv`, the catfile prevailing with a warning) or,
written by another tool, the only catfile with the LoB columns of the peril and its entity and
peril codes in its name. From the previous year inputs, each step switches one group of inputs to
N (0b N-1 recomputed, 0c run settings, 1 deleted LoBs, 2 frequency, 3 miss factors, 4 PML, 5
threshold, 6 scenarios and custom tables, 7 laws and custom <-> fitted switches, 8 correlations, 9
new and renamed LoBs = N), with the same random numbers at every step (addressed by LoB name; a
renamed LoB keeps its previous year name until step 9). A switch that makes a LoB invalid (a mix
of the two years, e.g. the N PML below the N-1 loss at RP2) is deferred to the next step and
reported (`YOY-DEFERRED`). A step without change is not computed (effect exactly 0); a LoB is
calibrated once per distinct input; a step that changes some LoBs copies the simulated losses of
the others; step 9 is the N run. Each step is measured on its catfile: mean, AEP 200, OEP 200 and
STEC of the total and of each LoB, total AEP at RP 5, 10, 20, 50, 100, 200, 500, 1,000 and 2,000,
diversification benefit. Run in the worker of the peril after its N outputs: the N outputs are
the same with or without year-on-year analysis. The step table is written in `run.log`.

### `multiline.decision`
Decision helper ([decision_helper.md](decision_helper.md)), run by
`python main.py <inputs> <outputs> decision-helper` (`run(..., mode="decision-helper")`). The
inputs are read as for the model (`load_perils(..., default_law=...)`: `Distributions_LoB.csv`
optional, its laws kept as the current choice), then `analysis.py` fits the four laws on every
scenario LoB (`multiline.severity.fitting.fit_law`) and gives, per law, whether it reproduces the
scenarios, the mean event loss capped at the PML, the mean annual loss, the exact OEP at the
report return periods, the return period at which the PML is reached and the GPD shape; per LoB,
the spread of the three two-parameter laws at RP 200 and 1000, the flags (`DH-*`) and the law
proposed (`DEFAULT_LAW`, the Lognormal). `outputs.py` writes `decision_helper.html` (same page
and style as `report.html`), `decision_helper.xlsx`, the two tables of `details/` and the
proposed `Distributions_LoB.csv` of each peril; `run.py` drives it. No simulation, nothing random:
a few seconds for a whole input folder.

## Windows robustness

The entities run the tool on Windows. Run names are made valid folder names, paths longer than
Windows accepts are announced, Excel lock files (`~$...`) are ignored, an output folder that
cannot be created or an unexpected error gives a clear message (the details go to `run.log`),
`main.py` checks the Python version and explains a failed package installation, and the catfiles
use Windows line endings as R wrote them. The whole suite also passes on Python 3.11, the oldest
version supported.

## Tests

After any change of the code, check that the results did not move (about 10 seconds):

```
cd tool
python -m unittest discover tests -v
```

`test_regression.py` runs a small previous year and N (4 perils of 4 entities, scenario and
custom LoBs, every kind of year-on-year change, a renamed LoB; 100,000 simulated years, 10,000
catfile years) from `templates/example_inputs` (Run sheet replaced by these smaller settings),
then compares a fingerprint of every output CSV file (per numeric column: count, sum, min, max;
per text column: a hash of its values) with `tests/data/expected_fingerprints.csv`, numbers within
a relative 1e-9. When a change of the results is intended and explained, freeze the new results
with `python tests/test_regression.py --update` and commit the new file with the change.

`test_decision_helper.py` checks the laws, flags and outputs of the decision helper;
`test_command_line.py` the arguments, the run folder and the offline installation of the
packages. The tests of the zips delivered with the tool are in `delivery/`.
