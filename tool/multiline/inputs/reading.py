"""Reading of the input folder.

Input folder layout:

    inputs/
    ├── parameters.xlsx                   sheet Run (run settings) + sheet Perils (one row per peril folder)
    └── ... <peril>/                      (any depth, listed in the Perils sheet)
        ├── Multiline_miss_factors.csv
        ├── Multiline_severity_correlation_matrix.csv
        ├── Multiline_loss_scenarios.csv + Distributions_LoB.csv   (scenario LoBs)
        └── Multiline_loss_custom.csv                               (custom LoBs)

In a decision helper run (decision_helper=True), Distributions_LoB.csv is optional: the law of each
scenario LoB is the default law of the decision helper (multiline.decision.analysis), the laws of the
file, when it exists, are kept apart as the current choice of the entity (PerilInputs.current_laws) and
a problem of the file is a warning, not an error (the file is what the decision helper helps to fill).

Only the current format is read. An input folder of the R tool (one
user_choice/user_choice_parameters.xlsx per peril) is converted once with convert_r_inputs.py
(multiline.inputs.legacy).

Readers never raise on bad content: every problem is added to an IssueLog with the
file, the location and a hint, and reading goes on to report as many problems as
possible in one run. The CSV regional format is detected automatically.
"""

from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import numpy as np
import pandas as pd

from multiline.common.issues import IssueLog
from multiline.common.layout import SNAPSHOT_DIR
from multiline.common.model import (LobInputs, PerilInputs, PerilParameters, RunSettings, Scenario, SeverityLaw,
                                    parse_severity_law)
from multiline.common.referential import FREE_PARAMETERS, REFERENTIAL, canonical_name, free_code, resolve_code
from multiline.inputs.checks import check_peril, check_run_inputs
from multiline.inputs.csv_format import CsvFormatError, parse_number, read_csv_table
from multiline.inputs.parameters import (FOLDER_KEY, PARAMETERS_FILE, PERILS_SHEET, PERIL_PARAMETER_SPECS,
                                         RUN_SETTING_SPECS, RUN_SHEET, read_parameters_workbook)

MISS_FACTORS_FILE = "Multiline_miss_factors.csv"
CORRELATION_FILE = "Multiline_severity_correlation_matrix.csv"
SCENARIOS_FILE = "Multiline_loss_scenarios.csv"
DISTRIBUTIONS_FILE = "Distributions_LoB.csv"
CUSTOM_FILE = "Multiline_loss_custom.csv"

# canonical column -> accepted header spellings (compared in lower case, without spaces/underscores)
SCENARIO_COLUMNS = {
    "lob": ("lobname", "lob"),
    "threshold": ("threshold",),
    "return_period_1": ("rp1",),
    "loss_1": ("lossrp1",),
    "return_period_2": ("rp2",),
    "loss_2": ("lossrp2",),
    "pml": ("limit", "pml"),
}
MISS_FACTOR_COLUMNS = {"lob": ("lobname", "lob"), "miss_factor": ("missfactor",)}
DISTRIBUTION_COLUMNS = {"lob": ("lobname", "lob"), "law": ("distribution", "law")}


@dataclass
class RawPeril:
    """Peril inputs as read from the files, before the consistency checks."""

    name: str
    folder: Path
    parameters: dict = field(default_factory=dict)       # key -> typed value (None if invalid)
    miss_factors: dict = None                            # LoB -> float
    correlation: pd.DataFrame = None                     # labelled as in the file
    scenarios: dict = None                               # LoB -> {field: float}
    laws: dict = None                                    # LoB -> raw law name
    custom_percentiles: np.ndarray = None
    custom_losses: dict = None                           # LoB -> np.ndarray
    current_laws: dict = None                            # decision helper: LoB -> law of Distributions_LoB.csv
    csv_formats: dict = field(default_factory=dict)      # file name -> detected CsvFormat


# ------------------------------------------------------------------ parameter values

def _parse_float(raw):
    if isinstance(raw, bool):
        raise ValueError("not a number")
    if isinstance(raw, (int, float)):
        return float(raw)
    text = "".join(str(raw).split()).replace("'", "")
    if text.count(",") == 1 and "." not in text:
        text = text.replace(",", ".")
    return float(text)


def convert_parameter(spec, raw, log, file):
    """Convert a raw workbook value according to its specification (None if invalid)."""
    location = f"parameter '{spec.label}'"
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if spec.default is not None:
            return convert_parameter(spec, spec.default, log, file)
        if spec.required:
            log.error("CHK-PARAM-MISSING", "value missing", file, location, "fill the yellow cell")
        return None

    if spec.kind == "choice":
        if spec.key in REFERENTIAL:
            name = canonical_name(spec.key, raw)
            if name is None and spec.key in FREE_PARAMETERS:
                name = " ".join(str(raw).split())  # free value, used as is
                if not free_code(name):
                    log.error("CHK-PARAM-VALUE", f"'{raw}' cannot be used as a code (no letter or digit)", file,
                              location)
                    return None
        else:
            lowered = {choice.lower(): choice for choice in spec.choices}
            name = lowered.get(" ".join(str(raw).split()).lower())
        if name is None:
            allowed = list(spec.choices)
            shown = ", ".join(allowed) if len(allowed) <= 8 else "see the drop-down list of the template"
            log.error("CHK-PARAM-VALUE", f"'{raw}' is not an allowed value", file, location, f"allowed: {shown}")
        return name

    if spec.kind in ("int", "float"):
        try:
            number = _parse_float(raw)
        except ValueError:
            log.error("CHK-PARAM-VALUE", f"'{raw}' is not a number", file, location)
            return None
        if spec.kind == "int":
            if not float(number).is_integer():
                log.error("CHK-PARAM-VALUE", f"{raw} is not a whole number", file, location)
                return None
            number = int(number)
        if spec.strictly_positive and number <= 0:
            log.error("CHK-PARAM-VALUE", f"{raw} must be > 0", file, location)
            return None
        if spec.minimum is not None and number < spec.minimum:
            log.error("CHK-PARAM-VALUE", f"{raw} must be >= {spec.minimum:g}", file, location)
            return None
        return number

    if spec.kind == "path":
        return Path(str(raw).strip()).expanduser()
    return str(raw).strip()


# ------------------------------------------------------------------ parameters.xlsx

RUN_SHEET_LABEL = f"{PARAMETERS_FILE} (sheet {RUN_SHEET})"
PERILS_SHEET_LABEL = f"{PARAMETERS_FILE} (sheet {PERILS_SHEET})"


@dataclass
class ParametersWorkbook:
    """Content of parameters.xlsx (found=False when the input folder has none)."""

    found: bool = False
    run_values: dict = field(default_factory=dict)      # key -> raw value
    peril_rows: dict = field(default_factory=dict)      # folder key -> (Excel row, {key: raw value}, folder as typed)


def folder_key(text):
    """Comparable form of a peril folder path: forward slashes, no ./, case-insensitive."""
    path = PurePosixPath(str(text).strip().replace("\\", "/")).as_posix().strip("/")
    return path.lower() or "."


def read_parameters(inputs_dir, log):
    """Read inputs/parameters.xlsx. Returns a ParametersWorkbook, or None if it cannot be read.

    Rows of the Perils sheet without a folder or listing a folder twice are reported
    (CHK-PERIL-ROW) and left out.
    """
    path = Path(inputs_dir) / PARAMETERS_FILE
    if not path.is_file():
        return ParametersWorkbook(found=False)
    try:
        run_values, rows = read_parameters_workbook(path)
    except Exception as error:  # corrupted or non-Excel file, missing sheet
        log.error("CHK-FILE-FORMAT", f"cannot read the workbook ({error})", PARAMETERS_FILE,
                  hint="start again from templates/parameters.xlsx")
        return None
    workbook = ParametersWorkbook(found=True, run_values=run_values)
    for row, values in rows:
        folder = values.pop(FOLDER_KEY, None)
        location = f"row {row}"
        if folder is None:
            log.error("CHK-PERIL-ROW", "values without a peril folder", PERILS_SHEET_LABEL, location,
                      "fill the 'Peril folder' column or clear the row")
            continue
        key = folder_key(folder)
        if key in workbook.peril_rows:
            first_row = workbook.peril_rows[key][0]
            log.error("CHK-PERIL-ROW", f"peril folder '{folder}' already listed in row {first_row}",
                      PERILS_SHEET_LABEL, location, "keep one row per peril folder")
            continue
        workbook.peril_rows[key] = (row, values, str(folder))
    return workbook


# Characters Windows refuses in a file or folder name, and its reserved names
WINDOWS_FORBIDDEN_CHARACTERS = '<>:"/\\|?*'
WINDOWS_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                          *(f"LPT{i}" for i in range(1, 10))}


def safe_folder_name(text, default="run"):
    """A folder name valid on Windows: forbidden and control characters replaced by '_', no
    trailing dot or space, reserved names (CON, NUL, COM1...) suffixed with '_'."""
    name = "".join("_" if ch in WINDOWS_FORBIDDEN_CHARACTERS or ord(ch) < 32 else ch for ch in str(text))
    name = name.strip().rstrip(". ")
    if not name:
        return default
    if name.split(".")[0].upper() in WINDOWS_RESERVED_NAMES:
        name = f"{name}_"
    return name


def read_run_settings(inputs_dir, log, workbook=None):
    """Run settings from the Run sheet of parameters.xlsx.

    Returns None when parameters.xlsx is absent or a setting is invalid (the run cannot start).
    """
    inputs_dir = Path(inputs_dir)
    if workbook is None:
        workbook = read_parameters(inputs_dir, log)
        if workbook is None:
            return None
    if not workbook.found:
        log.error(
            "CHK-RUN-SETTINGS",
            f"{PARAMETERS_FILE} not found in the input folder",
            PARAMETERS_FILE,
            hint=f"copy templates/{PARAMETERS_FILE} into the input folder and fill it; an input folder of the "
                 "R tool is converted once with convert_r_inputs.py (tool folder)",
        )
        return None

    file = RUN_SHEET_LABEL
    errors_before = len(log.errors)
    values = {spec.key: convert_parameter(spec, workbook.run_values.get(spec.key), log, file)
              for spec in RUN_SETTING_SPECS}
    if len(log.errors) > errors_before:
        return None

    def absolute(folder):
        if folder is None:
            return None
        return folder if folder.is_absolute() else (inputs_dir / folder).resolve()

    run_name = safe_folder_name(values["run_name"])
    if run_name != str(values["run_name"]).strip():
        log.warning("CHK-RUN-NAME", f"run name '{values['run_name']}' is not a valid folder name on Windows: "
                    f"'{run_name}' is used", file, hint='avoid < > : " / \\ | ? * and a trailing dot')
    settings = RunSettings(
        run_name=run_name,
        output_dir=absolute(values["output_folder"]),
        simulated_years=values["simulated_years"],
        catfile_years=values["catfile_years"],
        full_size_catfile=values["full_size_catfile"] == "Yes",
        previous_year_inputs=absolute(values["previous_year_inputs"]),
        previous_year_outputs=absolute(values["previous_year_outputs"]),
        source=PARAMETERS_FILE,
    )
    if settings.catfile_years > settings.simulated_years or settings.simulated_years % settings.catfile_years:
        log.error(
            "CHK-RUN-SETTINGS",
            f"simulated years ({settings.simulated_years:,}) must be a multiple of the catfile years "
            f"({settings.catfile_years:,})",
            file,
            hint="e.g. 1,000,000 simulated years and 50,000 catfile years",
        )
        return None
    return settings


# ------------------------------------------------------------------ peril parameters

def read_peril_parameters(raw_peril, peril_row, log):
    """Peril parameters from its row of the Perils sheet.

    peril_row: (Excel row, {key: raw value}, folder as typed) or None when the folder is not listed.
    """
    if peril_row is None:
        log.error(
            "CHK-PERIL-NOT-LISTED",
            f"peril folder '{raw_peril.name}' is not listed in the {PERILS_SHEET} sheet",
            PARAMETERS_FILE,
            hint=f"add a row with Peril folder = {raw_peril.name} in {PERILS_SHEET_LABEL} (a peril folder of the "
                 "R tool: convert its input folder once with convert_r_inputs.py)",
        )
        return
    row, raw, _ = peril_row
    file = f"{PERILS_SHEET_LABEL} row {row}"
    raw_peril.parameters = {
        spec.key: convert_parameter(spec, raw.get(spec.key), log, file)
        for spec in PERIL_PARAMETER_SPECS
        if spec.kind != "computed"
    }


# ------------------------------------------------------------------ CSV tables

def _read_table(raw_peril, file, log, required=True):
    path = raw_peril.folder / file
    if not path.is_file():
        if required:
            log.error("CHK-FILE-MISSING", "file not found", file)
        return None
    try:
        table, csv_format = read_csv_table(path)
    except CsvFormatError as error:
        log.error("CHK-FILE-FORMAT", str(error), file)
        return None
    except OSError as error:
        log.error("CHK-FILE-FORMAT", f"cannot read the file ({error})", file)
        return None
    raw_peril.csv_formats[file] = csv_format
    return table, csv_format


def _normalise_header(text):
    return "".join(ch for ch in str(text).lower() if ch.isalnum())


def _map_columns(table, expected, file, log):
    """Rename the columns to their canonical names; None if a required column is missing."""
    found = {_normalise_header(column): column for column in table.columns}
    renames, missing = {}, []
    for canonical, spellings in expected.items():
        match = next((found[s] for s in spellings if s in found), None)
        if match is None:
            missing.append(canonical)
        else:
            renames[match] = canonical
    if missing:
        log.error(
            "CHK-COLUMNS",
            f"missing column(s): {', '.join(missing)}",
            file,
            hint=f"expected columns: {', '.join(spellings[0] for spellings in expected.values())}",
        )
        return None
    return table.rename(columns=renames)


def _number(text, csv_format, file, location, log):
    try:
        return parse_number(text, csv_format.decimal)
    except ValueError as error:
        log.error("CHK-NUMBER", f"'{text}' is not a valid number ({error})", file, location)
        return None


def _rows_by_lob(table, file, log):
    """Yield (row number in the file, LoB name, row) and report duplicated / empty LoB names."""
    seen = set()
    for index, row in table.iterrows():
        line = index + 2  # header is line 1
        lob = row["lob"].strip()
        if not lob:
            log.error("CHK-DUPLICATE-LOB", "empty LoB name", file, f"line {line}")
            continue
        if lob in seen:
            log.error("CHK-DUPLICATE-LOB", f"LoB '{lob}' appears more than once", file, f"line {line}")
            continue
        seen.add(lob)
        yield line, lob, row


def read_miss_factors(raw_peril, log):
    loaded = _read_table(raw_peril, MISS_FACTORS_FILE, log)
    if loaded is None:
        return
    table, csv_format = loaded
    table = _map_columns(table, MISS_FACTOR_COLUMNS, MISS_FACTORS_FILE, log)
    if table is None:
        return
    raw_peril.miss_factors = {}
    for line, lob, row in _rows_by_lob(table, MISS_FACTORS_FILE, log):
        # invalid values are kept as None so that the LoB still counts in the consistency checks
        raw_peril.miss_factors[lob] = _number(row["miss_factor"], csv_format, MISS_FACTORS_FILE, f"line {line} ({lob})", log)


def read_correlation(raw_peril, log):
    loaded = _read_table(raw_peril, CORRELATION_FILE, log)
    if loaded is None:
        return
    table, csv_format = loaded
    row_labels = [label.strip() for label in table.iloc[:, 0]]
    column_labels = [label.strip() for label in table.columns[1:]]
    values = np.full((len(row_labels), len(column_labels)), np.nan)
    for i, row_label in enumerate(row_labels):
        for j, column_label in enumerate(column_labels):
            number = _number(table.iat[i, j + 1], csv_format, CORRELATION_FILE, f"row {row_label}, column {column_label}", log)
            if number is not None:
                values[i, j] = number
    for labels, axis in ((row_labels, "row"), (column_labels, "column")):
        duplicates = sorted({label for label in labels if labels.count(label) > 1})
        if duplicates:
            log.error("CHK-DUPLICATE-LOB", f"LoB(s) {', '.join(duplicates)} appear in more than one {axis}", CORRELATION_FILE)
            return
    raw_peril.correlation = pd.DataFrame(values, index=row_labels, columns=column_labels)


def read_scenarios(raw_peril, log):
    loaded = _read_table(raw_peril, SCENARIOS_FILE, log, required=False)
    if loaded is None:
        return
    table, csv_format = loaded
    table = _map_columns(table, SCENARIO_COLUMNS, SCENARIOS_FILE, log)
    if table is None:
        return
    raw_peril.scenarios = {}
    for line, lob, row in _rows_by_lob(table, SCENARIOS_FILE, log):
        numbers = {
            column: _number(row[column], csv_format, SCENARIOS_FILE, f"line {line} ({lob}), column {column}", log)
            for column in SCENARIO_COLUMNS
            if column != "lob"
        }
        raw_peril.scenarios[lob] = numbers  # may hold None for invalid cells


def read_distributions(raw_peril, log, required=True):
    loaded = _read_table(raw_peril, DISTRIBUTIONS_FILE, log, required=required and raw_peril.scenarios is not None)
    if loaded is None:
        return
    table, _ = loaded
    table = _map_columns(table, DISTRIBUTION_COLUMNS, DISTRIBUTIONS_FILE, log)
    if table is None:
        return
    raw_peril.laws = {lob: row["law"] for _, lob, row in _rows_by_lob(table, DISTRIBUTIONS_FILE, log)}


def read_custom(raw_peril, log):
    loaded = _read_table(raw_peril, CUSTOM_FILE, log, required=False)
    if loaded is None:
        return
    table, csv_format = loaded
    headers = [_normalise_header(column) for column in table.columns]
    if "percentile" not in headers:
        log.error("CHK-COLUMNS", "missing column: Percentile", CUSTOM_FILE, hint="first column: Percentile, then one column per LoB")
        return
    percentile_column = table.columns[headers.index("percentile")]
    lob_columns = [column for column in table.columns if column != percentile_column]
    if not lob_columns:
        log.error("CHK-COLUMNS", "no LoB column", CUSTOM_FILE)
        return
    duplicates = sorted({lob for lob in lob_columns if lob_columns.count(lob) > 1})
    if duplicates:
        log.error("CHK-DUPLICATE-LOB", f"LoB(s) {', '.join(duplicates)} appear in more than one column", CUSTOM_FILE)
        return

    def column_values(column):
        values = [
            _number(text, csv_format, CUSTOM_FILE, f"line {index + 2}, column {column}", log)
            for index, text in enumerate(table[column])
        ]
        return None if any(value is None for value in values) else np.array(values, dtype=float)

    raw_peril.custom_percentiles = column_values(percentile_column)
    raw_peril.custom_losses = {}
    for lob in lob_columns:
        raw_peril.custom_losses[lob.strip()] = column_values(lob)  # None if a cell is invalid


def read_current_laws(raw_peril, log, default_law):
    """Decision helper: Distributions_LoB.csv read as the current choice of the entity (optional, its
    problems are warnings); every scenario LoB gets default_law for the calibration."""
    file_log = IssueLog()
    read_distributions(raw_peril, file_log, required=False)
    for issue in file_log.issues:
        log.warning(issue.code, f"{issue.message} (current laws not shown)" if issue.severity == "ERROR"
                    else issue.message, issue.file, issue.location, issue.hint)
    current = {}
    for lob in sorted(raw_peril.scenarios or ()):
        name = (raw_peril.laws or {}).get(lob)
        law = parse_severity_law(name)
        if name is not None and (law is None or law is SeverityLaw.CUSTOM):
            log.warning("DH-CURRENT-LAW", f"unknown severity law '{name}'", DISTRIBUTIONS_FILE, lob,
                        hint="allowed: Lognormal, Weibull, Generalized Pareto, Pareto Right Truncated")
            law = None
        current[lob] = law
    if raw_peril.laws is not None:
        missing = [lob for lob in sorted(raw_peril.scenarios or ()) if lob not in raw_peril.laws]
        if missing:
            log.warning("DH-CURRENT-LAW", f"LoB(s) without a law: {', '.join(missing)}", DISTRIBUTIONS_FILE,
                        hint="the decision helper proposes one")
    raw_peril.current_laws = current if raw_peril.laws is not None else None
    raw_peril.laws = None if raw_peril.scenarios is None else {lob: default_law.value for lob in raw_peril.scenarios}


def read_raw_peril(peril_dir, name, peril_row, log, default_law=None):
    """Read every input file of a peril. default_law (decision helper run): Distributions_LoB.csv is
    optional and every scenario LoB is calibrated with default_law (read_current_laws)."""
    peril_dir = Path(peril_dir)
    raw_peril = RawPeril(name=name, folder=peril_dir)
    read_peril_parameters(raw_peril, peril_row, log)
    read_miss_factors(raw_peril, log)
    read_correlation(raw_peril, log)
    read_scenarios(raw_peril, log)
    if default_law is None:
        read_distributions(raw_peril, log)
    else:
        read_current_laws(raw_peril, log, default_law)
    read_custom(raw_peril, log)
    if raw_peril.scenarios is None and raw_peril.custom_losses is None and not log.codes("CHK-FILE-FORMAT"):
        if not (peril_dir / SCENARIOS_FILE).is_file() and not (peril_dir / CUSTOM_FILE).is_file():
            log.error(
                "CHK-FILE-MISSING",
                f"no severity input: provide {SCENARIOS_FILE} (+ {DISTRIBUTIONS_FILE}) and/or {CUSTOM_FILE}",
            )
    return raw_peril


# ------------------------------------------------------------------ assembly

def assemble_peril(raw_peril):
    """Build the validated PerilInputs (to call only when the checks found no error)."""
    p = raw_peril.parameters
    parameters = PerilParameters(
        entity=p["entity"],
        entity_code=resolve_code("entity", p["entity"]),
        peril=p["peril"],
        peril_code=REFERENTIAL["peril"][p["peril"]],
        zone=p["zone"],
        zone_code=resolve_code("zone", p["zone"]),
        currency=p["currency"],
        currency_code=resolve_code("currency", p["currency"]),
        amount_unit=p["amount_unit"],
        target_year=p["target_year"],
        frequency_mean=p["frequency_mean"],
        frequency_variance=p["frequency_variance"],
        first_event_id=p["first_event_id"],
        last_event_id=p["last_event_id"],
    )
    lobs = {}
    for lob in sorted(raw_peril.miss_factors):
        miss_factor = raw_peril.miss_factors[lob]
        if raw_peril.scenarios and lob in raw_peril.scenarios:
            lobs[lob] = LobInputs(
                name=lob,
                miss_factor=miss_factor,
                severity_law=parse_severity_law(raw_peril.laws[lob]),
                scenario=Scenario(**raw_peril.scenarios[lob]),
            )
        else:
            lobs[lob] = LobInputs(
                name=lob,
                miss_factor=miss_factor,
                severity_law=SeverityLaw.CUSTOM,
                custom_percentiles=raw_peril.custom_percentiles.copy(),
                custom_losses=raw_peril.custom_losses[lob].copy(),
            )
    names = list(lobs)
    correlation = raw_peril.correlation.loc[names, names].copy()
    return PerilInputs(
        name=raw_peril.name,
        folder=raw_peril.folder,
        parameters=parameters,
        lobs=lobs,
        correlation=correlation,
        input_order=[str(name) for name in raw_peril.correlation.columns],
        current_laws=raw_peril.current_laws,
    )


def peril_folder(peril_dir, inputs_dir):
    """Folder of a peril relative to the input folder, with forward slashes ("." for the input folder)."""
    return Path(peril_dir).relative_to(inputs_dir).as_posix()


def peril_name(peril_dir, inputs_dir):
    """Name of a peril (and of its output folder): its folder path relative to the input folder,
    with forward slashes; the name of the input folder when the input folder is itself the peril
    folder (Peril folder "." in the Perils sheet)."""
    folder = peril_folder(peril_dir, inputs_dir)
    return (Path(inputs_dir).resolve().name or "peril") if folder == "." else folder


def _load_peril(peril_dir, name, peril_row, default_law=None):
    log = IssueLog()
    raw_peril = read_raw_peril(peril_dir, name, peril_row, log, default_law)
    check_peril(raw_peril, log)  # runs on whatever could be read, to report every problem at once
    if log.has_errors:
        return None, log
    return assemble_peril(raw_peril), log


def load_peril(peril_dir, inputs_dir=None):
    """Read and check one peril folder. Returns (PerilInputs or None, IssueLog).

    inputs_dir (default: the parent folder) holds the parameters.xlsx listing the peril.
    """
    peril_dir = Path(peril_dir)
    inputs_dir = Path(inputs_dir) if inputs_dir else peril_dir.parent
    name = peril_name(peril_dir, inputs_dir)
    log = IssueLog()
    workbook = read_parameters(inputs_dir, log)
    if workbook is None:
        return None, log
    peril, peril_log = _load_peril(peril_dir, name,
                                   workbook.peril_rows.get(folder_key(peril_folder(peril_dir, inputs_dir))))
    log.issues.extend(peril_log.issues)
    return (None if log.has_errors else peril), log


def check_listed_folders(inputs_dir, peril_dirs, workbook, log):
    """Report the rows of the Perils sheet whose folder is missing or holds no peril files."""
    found = {folder_key(peril_folder(peril_dir, inputs_dir)) for peril_dir in peril_dirs}
    for key, (row, _, folder) in workbook.peril_rows.items():
        if key in found:
            continue
        path = Path(inputs_dir) / folder.replace("\\", "/")
        if path.is_dir():
            message = f"peril folder '{folder}' holds no {MISS_FACTORS_FILE}"
            hint = "put the peril CSV files in this folder"
        else:
            message = f"peril folder '{folder}' not found in the input folder"
            hint = "check the spelling (path relative to the input folder, e.g. Marine or entity/Marine)"
        log.error("CHK-PERIL-FOLDER", message, PERILS_SHEET_LABEL, f"row {row}", hint)


def load_perils(inputs_dir, peril_dirs, settings, workbook, run_log, default_law=None):
    """Read and check every peril, then run the cross-peril checks.

    Returns {peril name: (PerilInputs or None, IssueLog)}, the name being the folder
    path relative to inputs_dir. Problems of the Perils sheet itself go to run_log.
    default_law: decision helper run (see read_raw_peril).
    """
    check_listed_folders(inputs_dir, peril_dirs, workbook, run_log)
    perils = {}
    for peril_dir in peril_dirs:
        folder = peril_folder(peril_dir, inputs_dir)
        name = peril_name(peril_dir, inputs_dir)
        if name in perils:          # input folder named like one of its peril sub-folders
            name = folder
        perils[name] = _load_peril(peril_dir, name, workbook.peril_rows.get(folder_key(folder)), default_law)
    check_run_inputs(settings, perils)
    return perils


def find_peril_dirs(inputs_dir):
    """Return the peril folders found anywhere under inputs_dir, sorted by path.

    A peril folder holds Multiline_miss_factors.csv.
    """
    inputs_dir = Path(inputs_dir)
    return sorted({marker.parent for marker in inputs_dir.rglob(MISS_FACTORS_FILE)
                   if SNAPSHOT_DIR not in marker.relative_to(inputs_dir).parts})


def load_folder(inputs_dir, log=None):
    """(workbook, settings, {peril name: (PerilInputs or None, IssueLog)}) of an input folder, read as the
    run reads it (problems of parameters.xlsx in log)."""
    log = log if log is not None else IssueLog()
    workbook = read_parameters(inputs_dir, log)
    settings = read_run_settings(inputs_dir, log, workbook)
    return workbook, settings, load_perils(inputs_dir, find_peril_dirs(inputs_dir), settings, workbook, log)
