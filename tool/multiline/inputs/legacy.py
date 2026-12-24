"""Conversion of a legacy input folder (R tool format) to the current format.

Legacy: one user_choice/user_choice_parameters.xlsx per peril, mixing peril
parameters and run settings, with the CSV format declared by the user.
Current: one parameters.xlsx at the root of the input folder (sheet Run + one row per
peril in sheet Perils). The CSV files are copied unchanged (their format is detected
automatically).
"""

import shutil
from pathlib import Path

from openpyxl import load_workbook

from multiline.common.referential import REFERENTIAL, canonical_name
from multiline.inputs.parameters import (FOLDER_KEY, PARAMETERS_FILE, PERIL_PARAMETER_SPECS, RUN_SETTING_SPECS,
                                         build_parameters_workbook)


LEGACY_USER_CHOICE = Path("user_choice") / "user_choice_parameters.xlsx"


class ConversionError(RuntimeError):
    pass


def read_legacy_user_choice(path):
    """{variable: value} from the legacy user_choice_parameters.xlsx (columns variable / user_choice).

    Only the first two columns are read: the legacy template keeps its drop-down lists
    in far-right columns (up to XFD), which makes a full read slow.
    """
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        values = {}
        for variable, value in workbook.worksheets[0].iter_rows(min_row=2, max_col=2, values_only=True):
            if isinstance(variable, str) and variable.strip():
                values[variable.strip()] = value.strip() if isinstance(value, str) else value
        return values
    finally:
        workbook.close()


def _peril_values(legacy):
    values = {}
    for spec in PERIL_PARAMETER_SPECS:
        if not spec.legacy_name:
            continue
        value = legacy.get(spec.legacy_name)
        if spec.key in REFERENTIAL:
            value = canonical_name(spec.key, value) or value  # unknown values kept: flagged in the workbook
        values[spec.key] = value
    return values


def _run_values(legacy):
    values = {spec.key: legacy.get(spec.legacy_name) for spec in RUN_SETTING_SPECS if spec.legacy_name}
    graphs = values.get("plots")
    if isinstance(graphs, str):
        values["plots"] = "Yes" if graphs.strip().lower() == "yes" else "No"
    return {key: value for key, value in values.items() if value is not None}


def convert_legacy_inputs(source_dir, target_dir):
    """Write a current-format copy of a legacy input folder. Returns a list of report lines."""
    source_dir, target_dir = Path(source_dir), Path(target_dir)
    if not source_dir.is_dir():
        raise ConversionError(f"input folder not found: {source_dir}")
    if target_dir.exists() and any(target_dir.iterdir()):
        raise ConversionError(f"target folder is not empty: {target_dir}")

    legacy_files = sorted(source_dir.rglob(LEGACY_USER_CHOICE.name))
    legacy_files = [path for path in legacy_files if path.parent.name == LEGACY_USER_CHOICE.parent.name]
    if not legacy_files:
        raise ConversionError(f"no legacy {LEGACY_USER_CHOICE.as_posix()} found in {source_dir}")

    shutil.copytree(source_dir, target_dir, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns(LEGACY_USER_CHOICE.parent.name, "~$*"))
    report, run_values, perils = [], None, []
    for legacy_file in legacy_files:
        relative = legacy_file.parent.parent.relative_to(source_dir).as_posix()
        legacy = read_legacy_user_choice(legacy_file)
        perils.append({FOLDER_KEY: relative, **_peril_values(legacy)})
        report.append(f"{relative}: parameters moved to the {PARAMETERS_FILE} Perils sheet")

        values = _run_values(legacy)
        if run_values is None:
            run_values = values
        elif values != run_values:
            report.append(f"{relative}: run-level settings differ from the first peril, "
                          f"the first peril's values are kept in the {PARAMETERS_FILE} Run sheet")
    build_parameters_workbook(target_dir / PARAMETERS_FILE, run_values, perils)
    report.append(f"{PARAMETERS_FILE} written ({len(perils)} peril(s))")
    return report
