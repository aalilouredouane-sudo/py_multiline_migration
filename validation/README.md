# Validation of the multiline tool

Everything that proved the Python tool: the traceable tests, the comparisons with the R tool,
the input generators, the studies of the year-on-year analysis and their documentation. Once
the tool is validated, this folder is archived (git tag and GitHub release) and leaves the
main branch; it can be restored from the tag to run the tests again.

## Folder structure

```
validation/
├── paths.py                  # folders of the repository (tool, templates, outputs, R tool)
├── run_tests.py              # runs every test, writes the catalogue and the test report
├── build_evidence_package.py # evidence package per migration phase (Excel + Word)
├── converted_inputs.py       # R input folders converted to the current format for the Python tool
├── tests/                    # traceable tests (rules in docs/testing.md)
│   ├── evidence.py           # documented test case recording numerical evidence
│   ├── phases.py             # migration phases: their tests and their coverage of the R tool
│   ├── builders.py           # synthetic input folders for the tests
│   ├── test_*.py
│   └── data/                 # test input cases (R format) and frozen extracts of the R outputs
├── parity/                   # comparisons with the R tool (Python drivers and R scripts)
├── generators/               # sample input folders (with and without previous year)
├── studies/                  # year-on-year studies (standalone steps, sensitivity, order)
└── docs/
    ├── testing.md            # test documentation rules and R reference workflow
    ├── test_catalogue.md     # generated catalogue of every test
    ├── r_differences.md      # every difference between the R tool and the Python tool
    └── r_bugs.md             # bugs of the R tool found and fixed by the migration
```

The outputs (test reports, evidence packages, parity reports) are written outside the
repository, in `../o_py_multiline_migration/`.

## Running the tests

From the repository folder:

```
python3 validation/run_tests.py                  # full suite, catalogue and stored report
cd validation && python3 -m unittest discover tests -v   # plain unittest
python3 validation/build_evidence_package.py     # evidence package of every completed phase
```

The evidence package (`../o_py_multiline_migration/evidence/<timestamp>/`) summarises the
test results in `test_results_summary.docx` and `evidence_index.xlsx`, with one folder per
migration phase (Excel evidence workbook, Word summary, R coverage, R bugs fixed; the
large R vs Python comparisons for the distributions, the calibration, the simulation, the
downsizing and the whole tool). The whole-tool comparison needs the R reference runs, made
once with `python3 validation/parity/run_r_reference.py all` (and `python3 validation/parity/run_r_reference.py
<input folder>` for the real example).

See [validation/docs/testing.md](docs/testing.md) for the documentation rules of the tests and the
R reference workflow, and [validation/docs/test_catalogue.md](docs/test_catalogue.md) for the list of
tests.


The comparisons with the R tool need R and the R tool (folder `multiline/tools/r` next to the
work folder of the repository, see `paths.py`).
