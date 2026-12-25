"""Regenerate the blank parameter workbook templates/parameters.xlsx.

Usage:
    python templates/make_templates.py
"""

import sys
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_DIR / "tool"))

from multiline.common.layout import PARAMETERS_FILE  # noqa: E402
from multiline.inputs.parameters import build_parameters_workbook  # noqa: E402

if __name__ == "__main__":
    templates = REPO_DIR / "templates"
    for old in ("peril_parameters.xlsx", "run_settings.xlsx"):  # former two-workbook layout
        (templates / old).unlink(missing_ok=True)
    build_parameters_workbook(templates / PARAMETERS_FILE)
    print(f"Template written to {templates / PARAMETERS_FILE}")
