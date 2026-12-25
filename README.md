# py_multiline_migration

Python version of the **PS6 CAT Man-Made Multiline** tool (AXA GRM): scenario-based frequency ×
severity model of the man-made catastrophe losses per peril, ReMetrica catfile and
year-on-year analysis.

| Folder | Content | For |
|---|---|---|
| [tool/](tool) | the calibration tool: `main.py`, the `multiline` package, its documentation | the entities |
| [templates/](templates) | the input templates: `parameters.xlsx`, peril files, examples | the entities |
| [delivery/](delivery) | builds the zips of the packages and of the portable Python delivered with the tool | the model owner |

Start with [tool/README.md](tool/README.md).

The validation of the migration (181 tests, parity with the R tool, studies, evidence by
migration phase) is archived in the GitHub Release
[`validation-2026-12-23`](https://github.com/aalilouredouane-sudo/py_multiline_migration/releases/tag/validation-2026-12-23):
a zip with the tests and their final results; the `validation/` folder is in the repository at
that tag. The tool keeps its own non-regression test (`tool/tests`).
