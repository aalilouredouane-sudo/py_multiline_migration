# Testing and traceability

Every test of the migration is **documented, sourced and stored**, so that the
migration document can list the evidence that the Python tool works.

## Writing a test

Tests derive from `tests.evidence.TraceableTestCase` and start their docstring with:

```
[CAL-004] Weibull fit passes through both scenario points

Purpose: what the test demonstrates.
Source: where the expected value comes from (R reference file, analytical formula,
    technical documentation section, R bug number, migration decision...).
Expected: expected result and tolerance.
```

Numerical checks use `check_close`, `check_equal` or `check_true`: each check is
recorded as evidence (quantity, expected, actual, absolute and relative deviation,
tolerance, pass/fail). Test `TST-001` fails if any test is undocumented or if an
identifier is used twice.

## Identifier prefixes

| Prefix | Scope |
|---|---|
| `TST` | test framework itself |
| `APP` | entry point, run orchestration, robustness |
| `REF` | integrity of the frozen R reference extracts |
| `INP` | input reading (formats, auto-detection, conversion of R input folders) |
| `CHK` | input checks (blocking errors and warnings) |
| `DST` | probability distributions |
| `FRQ` | frequency calibration |
| `CAL` | severity calibration (fits on the scenarios, Nelder-Mead) |
| `SIM` | simulation |
| `DWN` | downsizing |
| `OUT` | output files (catfile, CSV) |
| `RPT` | automatic report (report.html, result_report.xlsx) |
| `WIN` | robustness on Windows PCs (names, paths, locks, console, launcher) |
| `BCK` | backtests |
| `PAR` | parity with the R tool |
| `BUG` | non-regression of R bugs fixed in Python |
| `E2E` | end-to-end runs |

## Running the tests

```
python3 validation/run_tests.py            # full suite + catalogue + stored report
python -m unittest discover tests -v  # plain unittest, nothing stored
```

`validation/run_tests.py` writes:

- `validation/docs/test_catalogue.md`: catalogue of every test, generated from the docstrings;
- `../o_py_multiline_migration/test_reports/<timestamp>/`:
  - `report.md`: summary and status per test,
  - `results.csv`: one row per test (status, duration, message, purpose, source, expected),
  - `evidence.csv`: one row per recorded check,
  - `environment.txt`: Python and package versions, git commit, uncommitted changes.

## R reference data

The parity tests compare against outputs of the legacy R tool on the generated test
cases, without needing R at test time. The test cases are in the R format (R reads them);
the Python tool reads the current format only, so the tests and parity scripts convert them
first with the conversion tool of the tool folder (`validation/converted_inputs.py`):

1. `python3 tests/data/generate_test_inputs.py` generates `tests/data/inputs/<case>/<peril>/`.
2. `python3 validation/parity/run_r_reference.py all` runs the R tool (patched paths only) into
   `../o_py_multiline_migration/r_reference/`.
3. `python3 validation/parity/extract_r_reference.py` freezes light extracts into
   `tests/data/r_reference/<case>/<peril>/` (fits dumped from the RData by
   `validation/parity/dump_r_fits.R`, backtests, AEP/OEP, catfile summary, and the ReMetrica catfile
   itself as `remetrica_catfile.csv`, byte for byte).
4. `Rscript validation/parity/dump_r_distributions.R <R tool>/02_functions/0-DistributionS4.R
   tests/data/r_reference/distributions` evaluates the R distribution functions (quantile,
   cdf, moments, ReMetrica parameters, generating functions, OEP) on a fixed grid of cases.
5. `python3 validation/parity/dump_r_calibration.py` fits the four laws with the R functions on 240
   scenario cases (`r_fits.csv`, inputs in `cases.csv`) and runs R's `optim` on 11
   Nelder-Mead test functions (`optim.csv`, `validation/parity/dump_r_optim.R`), into
   `tests/data/r_reference/calibration/`.
6. `Rscript validation/parity/dump_r_quantiles.R tests/data/r_reference/simulation` freezes R's
   `quantile(type = 4)` on 8 samples, and `python3 validation/parity/extract_r_event_years.py` freezes
   the event years of the full-size R simulations of the test runs (per peril and per
   pair of perils), both into `tests/data/r_reference/simulation/`.
7. `Rscript validation/parity/dump_r_downsizing.R <R tool>/02_functions ../o_py_multiline_migration/r_reference/calibration
   tests/data/r_reference` runs R's downsizing code verbatim on a synthetic simulation
   (20,000 years, 2,000 catfile years; simulation, catfile, downsizing check and STEC in
   hexadecimal into `tests/data/r_reference/downsizing/`) and R's
   `create_STEC_AEP_OEP_per_lob` on the ReMetrica catfile of every R test run (`stec.csv`,
   `catfile_aep_oep.csv` in `tests/data/r_reference/<case>/<peril>/`).

## Large comparisons with R (Excel reports)

Beyond the unit tests, `validation/parity/compare_distributions_with_r.py` compares R and Python on a
large grid of cases (614 severity laws, 47 frequencies, OEP grid: about 58,000
comparisons) and writes `../o_py_multiline_migration/parity/distributions_<timestamp>/
distributions_r_vs_python.xlsx`:

- each comparison holds the R value, the Python value and the **exact value** (same
  formula with 50 significant digits, mpmath), so that every difference is arbitrated;
- numbers are exchanged with R in hexadecimal notation (exact: R does not always round
  17-digit decimal strings correctly);
- every comparison gets a status (identical, equal within tolerance, or a documented
  category with its impact on the R results); any other difference is UNEXPLAINED and
  the tool exits with code 1.

Requires R (`Rscript`) and the Python package `mpmath`.

`validation/parity/compare_calibration_with_r.py` does the same for the severity calibration: 7,200
scenario cases (10 Poisson and Negative Binomial frequencies, RP1 from 1.02 times the
smallest feasible return period to 1,000, a range of RP2/RP1, Loss1/threshold,
Loss2/Loss1 and PML/Loss2) × 4 laws = 28,800 fits, written to
`../o_py_multiline_migration/parity/calibration_<timestamp>/calibration_r_vs_python.xlsx`
(sheets Summary, Status definitions, Fits with the fitted return periods, Python
corrections, Cases). The Python port is run exactly as R; the fits that Python changes on
purpose (BUG-005) are listed with their effect. Every difference must fall in a documented
status, otherwise it is UNEXPLAINED and the tool exits with code 1.

`validation/parity/compare_simulation_with_r.py` compares the simulations. R's own simulation function
(`multiline_losses`, run unchanged by `validation/parity/r_eval_simulation.R`) and the Python one
simulate 20 perils (5 frequencies × 4 sets of LoBs) over 1,000,000 years each. As the
random numbers differ, every comparison is a z-score: numbers of R and Python years
reaching the same loss (AEP and OEP of the total and of each LoB at 9 return periods),
each simulation against the exact OEP of the calibrated laws, mean annual losses, mean
number of events, simulated correlations. A z-score beyond ±4.5 (probability below 1e-5
for a correct simulation) is UNEXPLAINED. Report:
`../o_py_multiline_migration/parity/simulation_<timestamp>/simulation_r_vs_python.xlsx`.

`validation/parity/compare_downsizing_with_r.py` compares the downsizing exactly: the downsizing is
deterministic, so Python is applied to R's own simulations (the full-size catfiles of the
8 R test runs, and the synthetic R case frozen in hexadecimal) and must give R's kept
years, event IDs, losses, downsizing check, catfile AEP / OEP and STEC, and the same
catfile text. The only tolerated gap is explained in the report: R's full-size catfile
holds the losses rounded to 15 digits by `fwrite`, rounded separately from R's own
outputs (relative gap below 2e-14). No R run is needed. Report:
`../o_py_multiline_migration/parity/downsizing_<timestamp>/downsizing_r_vs_python.xlsx`.

`validation/parity/compare_end_to_end_with_r.py` is the final parity session: the whole Python tool is
run on the inputs of every R reference run (the 3 test cases and the real example
`granularity1`, run by R with `python3 validation/parity/run_r_reference.py <input folder>`), with the
same settings, and every deliverable is compared with R's. Deterministic ones exactly
(frequency, ReMetrica severity parameters, laws, catfile name, columns, model ID, event
IDs); random ones with z-scores of two independent samples, ±4.5 as above (catfile events,
mean annual loss, AEP and OEP at RP 200 and STEC of the total and every LoB, scenario
losses, simulated correlations). Power: a 5 % bias of the losses is detected on the total
of each peril; at LoB level the 50,000-year catfiles are too noisy for 5 %, the LoBs being
proven exactly in phases 2 to 5. Report:
`../o_py_multiline_migration/parity/end_to_end_<timestamp>/end_to_end_r_vs_python.xlsx`.

## Evidence package per phase

`validation/build_evidence_package.py` runs the whole suite once and writes
`../o_py_multiline_migration/evidence/<timestamp>/`:

| File | Content |
|---|---|
| `test_results_summary.docx` | Word summary: verdict of every phase, tests with their status and expected result, coverage of the R tool, R bugs fixed |
| `evidence_index.xlsx` | sheet Phases (verdict per phase), sheet Tests (every test with its phase) |
| `phase_<N>_<name>/phase_<N>_evidence.xlsx` | sheets Summary, Tests, Evidence (every recorded check), R coverage, R bugs, Reference data (frozen R results with SHA-256) |
| `phase_<N>_<name>/phase_<N>_test_results.docx` | Word summary of the phase |
| `phase_2_distributions/distributions_<ts>/`, `phase_3_calibration/calibration_<ts>/`, `phase_4_simulation/simulation_<ts>/`, `phase_5_downsizing_and_outputs/downsizing_<ts>/`, `phase_7_finalisation/end_to_end_<ts>/` | large R vs Python comparisons, run while building the package (`--skip-r` reuses the latest ones) |
| `full_test_run/` | report of the whole run and test catalogue |

A phase is **PROVEN** when all its tests pass and, for the distributions, the calibration,
the simulation, the downsizing and the end-to-end run, the comparison with R has no
UNEXPLAINED difference (and, for the
distributions, every Python value equals the exact value).

The phases, their tests and their coverage of the R tool (migrated, replaced, fixed,
planned for a later phase, dropped as dead code or by decision) are defined in
`tests/phases.py`. TST-004 checks that every test belongs to exactly one phase and that
every test cited in the R coverage exists. A new test must be added to its phase.

Requires `python-docx` (development tool only, not needed by the entities).
