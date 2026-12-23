"""Folders of the repository, for the validation scripts and tests.

    tool/          the calibration tool (package multiline, main.py)
    templates/     the input templates
    validation/    this folder: tests (tests/), comparisons with the R tool (parity/), input
                   generators (generators/), studies (studies/), documentation (docs/)

Importing this module puts the tool and every validation folder on sys.path, so that a script
of any validation folder imports multiline and the other validation scripts by their name.
A script of a validation sub-folder starts with:

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from paths import ...
"""

import sys
from pathlib import Path

VALIDATION_DIR = Path(__file__).resolve().parent
REPO_DIR = VALIDATION_DIR.parent
TOOL_DIR = REPO_DIR / "tool"
TEMPLATES_DIR = REPO_DIR / "templates"
TESTS_DIR = VALIDATION_DIR / "tests"
TEST_DATA_DIR = TESTS_DIR / "data"
REFERENCE_DIR = TEST_DATA_DIR / "r_reference"           # frozen extracts of the R outputs
DOCS_DIR = VALIDATION_DIR / "docs"
PARITY_DIR = VALIDATION_DIR / "parity"
GENERATORS_DIR = VALIDATION_DIR / "generators"
STUDIES_DIR = VALIDATION_DIR / "studies"
OUTPUT_ROOT = REPO_DIR.parent / f"o_{REPO_DIR.name}"     # outputs of the validation, outside the repository
WORK_DIR = REPO_DIR.parents[1]                           # folder holding the R tool (multiline/)
R_TOOL_DIR = WORK_DIR / "multiline" / "tools" / "r"
R_FUNCTIONS_DIR = R_TOOL_DIR / "calibration" / "02_functions"

for _folder in (STUDIES_DIR, GENERATORS_DIR, PARITY_DIR, VALIDATION_DIR, TOOL_DIR):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))
