"""Builders of synthetic input folders for the tests.

write_peril() writes a valid peril folder (3 scenario LoBs, optional custom LoB) and
accepts targeted modifications, so that each test changes exactly one thing.
"""

import shutil
from pathlib import Path

import numpy as np
import openpyxl

from multiline.workbooks import (
    FOLDER_KEY,
    PARAMETERS_FILE,
    PERIL_PARAMETER_SPECS,
    build_parameters_workbook,
    read_parameters_workbook,
)

DATA_DIR = Path(__file__).resolve().parent / "data"
LEGACY_TEMPLATE = DATA_DIR / "user_choice_parameters_template.xlsx"

# name -> (separator, decimal)
CSV_STYLES = {
    "English": (",", "."),
    "French": (";", ","),
    "German": (";", "."),
    "Tab": ("\t", "."),
}

BASE_PARAMETERS = {
    "entity": "AXA France",
    "peril": "Aviation",
    "zone": "France",
    "currency": "EUR - Euro",
    "amount_unit": "Units",
    "target_year": 2027,
    "frequency_mean": 0.1,
    "frequency_variance": 0.1,
    "first_event_id": 1,
    "last_event_id": 1_000_000,
}

# Feasible scenarios (RP1 well above the smallest feasible return period).
BASE_LOBS = {
    "Hull": {"law": "Lognormale", "threshold": 1e6, "rp1": 20, "loss1": 5e6, "rp2": 200, "loss2": 4e7,
             "pml": 2e8, "mf": 0.0},
    "Liability": {"law": "Generalized Pareto", "threshold": 5e5, "rp1": 25, "loss1": 3e6, "rp2": 250,
                  "loss2": 2.5e7, "pml": 1e8, "mf": 0.25},
    "Property": {"law": "Weibull", "threshold": 1e6, "rp1": 30, "loss1": 4e6, "rp2": 200, "loss2": 2e7,
                 "pml": 1e8, "mf": 0.5},
}

CUSTOM_PERCENTILES = np.linspace(0.0, 1.0, 11)
BASE_CUSTOM = {"Cargo": {"losses": np.linspace(2e5, 5e7, 11), "mf": 0.1}}

# Legacy user_choice spellings of the base values
LEGACY_VALUE_SPELLINGS = {"currency": {"EUR - Euro": "Euro Member Countries"}}


def modified_lobs(**changes):
    """BASE_LOBS with some fields changed, e.g. modified_lobs(Hull={"rp1": 5})."""
    return {name: {**lob, **changes.get(name, {})} for name, lob in BASE_LOBS.items()}


def number_text(value, decimal):
    value = float(value)
    text = str(int(value)) if value.is_integer() and abs(value) < 1e15 else repr(value)
    return text.replace(".", decimal)


def write_csv(path, header, rows, style="English"):
    separator, decimal = CSV_STYLES[style]
    lines = [separator.join(header)]
    for row in rows:
        lines.append(separator.join(cell if isinstance(cell, str) else number_text(cell, decimal) for cell in row))
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def default_correlation(names, rho=0.5):
    return {a: {b: 1.0 if a == b else rho for b in names} for a in names}


def write_legacy_user_choice(path, parameters, legacy_extra=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(LEGACY_TEMPLATE, path)
    values = {}
    for spec in PERIL_PARAMETER_SPECS:
        if spec.legacy_name and spec.key in parameters:
            value = parameters[spec.key]
            values[spec.legacy_name] = LEGACY_VALUE_SPELLINGS.get(spec.key, {}).get(value, value)
    values.update({"AoC_bool": "No", "simulation_size": 1_000_000, "simulation_catfile": 50_000})
    values.update(legacy_extra or {})
    workbook = openpyxl.load_workbook(path)
    sheet = workbook.worksheets[0]
    for row in sheet.iter_rows(min_row=2, max_col=2):
        if row[0].value in values:
            row[1].value = values[row[0].value]
    workbook.save(path)


def update_parameters_workbook(inputs_dir, run_values=None, peril_row=None):
    """Create or update inputs_dir/parameters.xlsx: merge run_values, add or replace peril_row."""
    path = Path(inputs_dir) / PARAMETERS_FILE
    run, perils = {}, []
    if path.is_file():
        stored_run, stored_perils = read_parameters_workbook(path)
        run = {key: value for key, value in stored_run.items() if value is not None}
        perils = [{key: value for key, value in row.items() if value is not None} for _, row in stored_perils]
    run.update(run_values or {})
    if peril_row is not None:
        perils = [row for row in perils if row.get(FOLDER_KEY) != peril_row[FOLDER_KEY]] + [peril_row]
    build_parameters_workbook(path, run, perils)
    return path


def write_peril(folder, *, parameters=None, lobs=None, custom=None, correlation=None, style="English",
                legacy=False, legacy_extra=None, listed=True, order=None, omit=(), raw_files=None):
    """Write a peril folder and return its path.

    parameters : overrides of BASE_PARAMETERS (value None removes the parameter)
    lobs       : {name: dict} scenario LoBs (default BASE_LOBS, see modified_lobs)
    custom     : {name: {"losses": array, "mf": float}} custom LoBs (default: none)
    correlation: {a: {b: rho}} (default 0.5 between all LoBs)
    style      : CSV style (English, French, German, Tab)
    legacy     : write user_choice/user_choice_parameters.xlsx instead of a row of parameters.xlsx
    listed     : add (or replace) the peril row in the parent folder's parameters.xlsx
    order      : {file key: list of LoB names} row order per file ("miss", "scenarios", "laws", "corr")
    omit       : file names not to write
    raw_files  : {file name: text} files written verbatim (after the others)
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    params = {**BASE_PARAMETERS, **(parameters or {})}
    params = {key: value for key, value in params.items() if value is not None}
    scenario_lobs = BASE_LOBS if lobs is None else lobs
    custom_lobs = custom or {}
    all_names = sorted([*scenario_lobs, *custom_lobs])
    order = order or {}
    corr = correlation or default_correlation(all_names)
    mf = {**{n: s["mf"] for n, s in scenario_lobs.items()}, **{n: c["mf"] for n, c in custom_lobs.items()}}

    def ordered(key, names):
        return order.get(key, list(names))

    files = {}
    if legacy:
        write_legacy_user_choice(folder / "user_choice" / "user_choice_parameters.xlsx", params, legacy_extra)
    elif listed:
        update_parameters_workbook(folder.parent, peril_row={FOLDER_KEY: folder.name, **params})

    files["Multiline_miss_factors.csv"] = (["LoBName", "MissFactor"], [[n, mf[n]] for n in ordered("miss", all_names)])
    corr_names = ordered("corr", all_names)
    files["Multiline_severity_correlation_matrix.csv"] = (
        [""] + corr_names, [[a] + [corr[a][b] for b in corr_names] for a in corr_names])
    if scenario_lobs:
        files["Multiline_loss_scenarios.csv"] = (
            ["LoBName", "Threshold", "RP1", "Loss_RP1", "RP2", "Loss_RP2", "Limit"],
            [[n, s["threshold"], s["rp1"], s["loss1"], s["rp2"], s["loss2"], s["pml"]]
             for n, s in ((n, scenario_lobs[n]) for n in ordered("scenarios", scenario_lobs))])
        files["Distributions_LoB.csv"] = (
            ["LoBName", "Distribution"], [[n, scenario_lobs[n]["law"]] for n in ordered("laws", scenario_lobs)])
    if custom_lobs:
        names = list(custom_lobs)
        files["Multiline_loss_custom.csv"] = (
            ["Percentile"] + names,
            [[p] + [custom_lobs[n]["losses"][i] for n in names] for i, p in enumerate(CUSTOM_PERCENTILES)])

    for name, (header, rows) in files.items():
        if name not in omit:
            write_csv(folder / name, header, rows, style)
    for name, text in (raw_files or {}).items():
        (folder / name).write_text(text, encoding="utf-8")
    return folder


def write_run_settings(inputs_dir, values=None):
    """Create or update the Run sheet of inputs_dir/parameters.xlsx."""
    return update_parameters_workbook(inputs_dir, run_values=values or {})
