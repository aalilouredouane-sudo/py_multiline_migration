# Testing and traceability

Every test of the migration is **documented, sourced and stored**, so that the
migration document can list the evidence that the Python tool works.

## Writing a test

Tests derive from `tests.evidence.TraceableTestCase` and start their docstring with:

```
[SEV-004] Weibull fit passes through both scenario points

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
| `INP` | input reading (formats, auto-detection, legacy files) |
| `CHK` | input checks (blocking errors and warnings) |
| `DST` | probability distributions |
| `FRQ` | frequency calibration |
| `SEV` | severity calibration |
| `SIM` | simulation |
| `DWN` | downsizing |
| `OUT` | output files (catfile, CSV) |
| `BCK` | backtests |
| `PAR` | parity with the R tool |
| `BUG` | non-regression of R bugs fixed in Python |
| `E2E` | end-to-end runs |

## Running the tests

```
python3 tools/run_tests.py            # full suite + catalogue + stored report
python -m unittest discover tests -v  # plain unittest, nothing stored
```

`tools/run_tests.py` writes:

- `docs/test_catalogue.md`: catalogue of every test, generated from the docstrings;
- `../o_py_multiline_migration/test_reports/<timestamp>/`:
  - `report.md`: summary and status per test,
  - `results.csv`: one row per test (status, duration, message, purpose, source, expected),
  - `evidence.csv`: one row per recorded check,
  - `environment.txt`: Python and package versions, git commit, uncommitted changes.

## R reference data

The parity tests compare against outputs of the legacy R tool on the generated test
cases, without needing R at test time:

1. `python3 tests/data/generate_test_inputs.py` generates `tests/data/inputs/<case>/<peril>/`.
2. `python3 tools/run_r_reference.py all` runs the R tool (patched paths only) into
   `../o_py_multiline_migration/r_reference/`.
3. `python3 tools/extract_r_reference.py` freezes light extracts into
   `tests/data/r_reference/<case>/<peril>/` (fits dumped from the RData by
   `tools/dump_r_fits.R`, backtests, AEP/OEP, catfile summary).
4. `Rscript tools/dump_r_distributions.R <R tool>/02_functions/0-DistributionS4.R
   tests/data/r_reference/distributions` evaluates the R distribution functions (quantile,
   cdf, moments, ReMetrica parameters, generating functions, OEP) on a fixed grid of cases.

## Large comparisons with R (Excel reports)

Beyond the unit tests, `tools/compare_distributions_with_r.py` compares R and Python on a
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

## Evidence package per phase

`tools/build_evidence_package.py` runs the whole suite once and writes
`../o_py_multiline_migration/evidence/<timestamp>/`:

| File | Content |
|---|---|
| `test_results_summary.docx` | Word summary: verdict of every phase, tests with their status and expected result, coverage of the R tool, R bugs fixed |
| `evidence_index.xlsx` | sheet Phases (verdict per phase), sheet Tests (every test with its phase) |
| `phase_<N>_<name>/phase_<N>_evidence.xlsx` | sheets Summary, Tests, Evidence (every recorded check), R coverage, R bugs, Reference data (frozen R results with SHA-256) |
| `phase_<N>_<name>/phase_<N>_test_results.docx` | Word summary of the phase |
| `phase_2_distributions/distributions_<ts>/` | large R vs Python comparison, run while building the package (`--skip-r` reuses the latest one) |
| `full_test_run/` | report of the whole run and test catalogue |

A phase is **PROVEN** when all its tests pass and, for the distributions, the comparison
with R has no UNEXPLAINED difference and every Python value equals the exact value.

The phases, their tests and their coverage of the R tool (migrated, replaced, fixed,
planned for a later phase, dropped as dead code or by decision) are defined in
`tests/phases.py`. TST-004 checks that every test belongs to exactly one phase and that
every test cited in the R coverage exists. A new test must be added to its phase.

Requires `python-docx` (development tool only, not needed by the entities).
