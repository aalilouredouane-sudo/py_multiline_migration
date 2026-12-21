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
