"""Parameter workbook: parameters.xlsx at the root of the input folder.

Sheets:
    Read me how to fill the workbook and the peril folders, colours and checks (not read by the tool)
    Run     run-level settings, one row per setting:
            A key (hidden) | B section | C parameter | D value | E unit | F description | G check | H example
    Perils  one row per peril folder:
            row 5 keys (hidden) | row 6 headers | row 7 descriptions | data from row 8
            A peril folder | one column per peril parameter | last column: check
    Lists   (hidden) allowed values of the drop-down lists

One list of parameter specifications drives both the generation of the workbook
(layout, drop-down lists, live checks in Excel) and its reading, so the two can never
diverge. Values are found by their key (hidden column A of Run, hidden row 5 of Perils):
rows and columns can be moved or relabelled without breaking the reading.
"""

from dataclasses import dataclass
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from multiline import __version__
from multiline.common.layout import (CORRELATION_FILE, CUSTOM_FILE, DISTRIBUTIONS_FILE, MAPPING_FILE,
                                     MISS_FACTORS_FILE, SCENARIOS_FILE)
from multiline.common.referential import FREE_PARAMETERS, REFERENTIAL

README_SHEET = "Read me"
RUN_SHEET = "Run"
PERILS_SHEET = "Perils"
LISTS_SHEET = "Lists"
RUN_FIRST_ROW = 6
PERILS_KEY_ROW = 5
PERILS_FIRST_ROW = 8
PERILS_BLANK_ROWS = 20          # empty formatted rows offered below the filled ones
FOLDER_KEY = "folder"
CHECK_KEY = "check"
YES_NO = {"Yes": True, "No": False}


@dataclass(frozen=True)
class ParameterSpec:
    """Definition of one parameter: workbook label, kind, allowed values and description."""
    key: str
    section: str
    label: str
    kind: str                  # "choice", "int", "float", "text", "path", "computed"
    description: str
    unit: str = ""
    choices: dict = None       # allowed name -> code (kind "choice")
    required: bool = True
    default: object = None
    minimum: float = None      # inclusive
    strictly_positive: bool = False
    legacy_name: str = None    # variable name in the legacy user_choice_parameters.xlsx
    formula: str = None        # kind "computed": Excel formula, {key} placeholders = cell references


PERIL_PARAMETER_SPECS = (
    ParameterSpec("entity", "IDENTIFICATION", "Entity", "choice",
                  "AXA entity modelled (list = suggestions; another value is used as is in the catfile name).",
                  choices=REFERENTIAL["entity"], legacy_name="Entity.name"),
    ParameterSpec("peril", "IDENTIFICATION", "Peril", "choice", "Man-made peril modelled.",
                  choices=REFERENTIAL["peril"], legacy_name="MM_name"),
    ParameterSpec("zone", "IDENTIFICATION", "Geographical zone", "choice",
                  "Zone covered by the scenarios (list = suggestions; another value is used as is).",
                  choices=REFERENTIAL["zone"], legacy_name="Zone"),
    ParameterSpec("currency", "IDENTIFICATION", "Currency", "choice",
                  "Currency of the amounts in the CSV files (list = suggestions; e.g. type CAD for another one).",
                  choices=REFERENTIAL["currency"], legacy_name="Currency"),
    ParameterSpec("amount_unit", "IDENTIFICATION", "Amount unit", "choice",
                  "Unit of the amounts in the CSV files (information only, no conversion).",
                  choices=REFERENTIAL["amount_unit"], legacy_name="pre_unit"),
    ParameterSpec("target_year", "IDENTIFICATION", "Target year", "int", "Financial year modelled (e.g. 2027).",
                  minimum=2000, legacy_name="Target.year"),
    ParameterSpec("frequency_mean", "FREQUENCY", "Annual mean", "float",
                  "Average number of events per year above the thresholds.",
                  unit="events / year", strictly_positive=True, legacy_name="frequency_mean"),
    ParameterSpec("frequency_variance", "FREQUENCY", "Annual variance", "float",
                  "Variance > mean: Negative Binomial. Variance <= mean: Poisson (variance ignored).",
                  unit="events² / year²", strictly_positive=True, legacy_name="frequency_var"),
    ParameterSpec("frequency_model", "FREQUENCY", "→ Frequency model used", "computed",
                  "Calculated from the mean and the variance.",
                  formula='=IF(AND(ISNUMBER({frequency_mean}),ISNUMBER({frequency_variance})),'
                          'IF({frequency_variance}>{frequency_mean},"Negative Binomial","Poisson"),"")'),
    ParameterSpec("first_event_id", "CATFILE", "First event ID", "int", "Lowest event ID of the catfile.",
                  minimum=1, default=1, legacy_name="EventIDMin"),
    ParameterSpec("last_event_id", "CATFILE", "Last event ID", "int",
                  "Highest event ID of the catfile (must leave room for all catfile events).",
                  minimum=1, default=1_000_000, legacy_name="EventIDMax"),
)

# Examples shown in grey next to the cells to fill (never used as values)
EXAMPLES = {
    "folder": "AXA France/Marine", "entity": "AXA France", "peril": "Marine", "zone": "France",
    "currency": "EUR - Euro", "amount_unit": "Units", "target_year": "2027", "frequency_mean": "0.25",
    "frequency_variance": "0.30",
    "first_event_id": "1", "last_event_id": "1,000,000",
    "run_name": "multiline_2027", "simulated_years": "1,000,000",
    "catfile_years": "50,000", "full_size_catfile": "No",
    "previous_year_inputs": r"D:\Multiline\outputs\multiline_2026_20260115_101500\inputs_snapshot",
    "previous_year_outputs": r"D:\Multiline\outputs\multiline_2026_20260115_101500",
}

RUN_SETTING_SPECS = (
    ParameterSpec("run_name", "RUN", "Run name", "text",
                  "Start of the name of the run folder, created in the output folder given in the command.",
                  required=False, default="run"),
    ParameterSpec("simulated_years", "SIMULATION", "Simulated years", "int",
                  "Number of simulated years (full simulation).", unit="years", default=1_000_000,
                  minimum=1_000, legacy_name="simulation_size"),
    ParameterSpec("catfile_years", "SIMULATION", "Catfile years", "int",
                  "Number of years kept in the ReMetrica catfile (simulated years must be a multiple).",
                  unit="years", default=50_000, minimum=100, legacy_name="simulation_catfile"),
    ParameterSpec("full_size_catfile", "OUTPUTS", "Full-size catfile", "choice",
                  "Also write the catfile of all simulated years (large file).",
                  choices=dict(zip(YES_NO, YES_NO)), default="No"),
    ParameterSpec("previous_year_inputs", "YEAR-ON-YEAR", "Previous year input folder", "path",
                  "Input folder of the previous year: empty = no year-on-year analysis.",
                  required=False),
    ParameterSpec("previous_year_outputs", "YEAR-ON-YEAR", "Previous year output folder", "path",
                  "Output folder of the previous year run (its catfiles give the published figures). Empty: the "
                  "run folder when the previous year input folder is its inputs_snapshot.",
                  required=False),
)

# ---------------------------------------------------------------------------- styles
_TITLE = Font(bold=True, size=14, color="FFFFFF")
_TITLE_FILL = PatternFill("solid", fgColor="00008F")      # AXA blue
_HEADER_FILL = PatternFill("solid", fgColor="D9DDEF")
_INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")      # yellow: to fill
_COMPUTED_FILL = PatternFill("solid", fgColor="EDEDED")   # grey: calculated
_SECTION_FONT = Font(bold=True, color="00008F")
_NOTE_FONT = Font(italic=True, color="595959")
_EXAMPLE_FONT = Font(italic=True, color="8C8C8C")                 # grey: example, not a value
_OK_FILL, _OK_FONT = PatternFill("solid", fgColor="E2F0D9"), Font(bold=True, color="2E7D32")
_KO_FILL, _KO_FONT = PatternFill("solid", fgColor="FBE2E2"), Font(bold=True, color="C62828")
_THIN = Side(style="thin", color="BFBFBF")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


# ---------------------------------------------------------------------------- check formulas

def _failures(spec, ref, refs, list_ranges):
    """(condition, message) pairs for a non-empty cell, in evaluation order.

    Excel's IF evaluates only the branch taken, so a later condition such as INT(ref)
    is only evaluated once ISNUMBER(ref) is known to be true.
    """
    pairs = []
    if spec.kind == "choice" and spec.key not in FREE_PARAMETERS:
        pairs.append((f"COUNTIF({list_ranges[spec.key]},{ref})=0", "not in the list"))
    if spec.kind in ("int", "float"):
        pairs.append((f"NOT(ISNUMBER({ref}))", "must be a number"))
        if spec.kind == "int":
            pairs.append((f"{ref}<>INT({ref})", "must be a whole number"))
        if spec.strictly_positive:
            pairs.append((f"{ref}<=0", "must be > 0"))
        if spec.minimum is not None:
            pairs.append((f"{ref}<{spec.minimum:g}", f"must be >= {spec.minimum:g}"))
        if spec.key == "last_event_id" and "first_event_id" in refs:
            pairs.append((f"{ref}<={refs['first_event_id']}", "must be > first event ID"))
    return pairs


def _nested_if(pairs, final):
    formula = final
    for condition, result in reversed(pairs):
        formula = f"IF({condition},{result},{formula})"
    return formula


def _run_check_formula(spec, ref, list_ranges):
    if spec.kind == "computed":
        return ""
    pairs = [(condition, f'"✖ {message.capitalize()}"')
             for condition, message in _failures(spec, ref, {}, list_ranges)]
    final = '"✔"'
    if spec.kind == "choice" and spec.key in FREE_PARAMETERS:
        final = f'IF(COUNTIF({list_ranges[spec.key]},{ref})>0,"✔","✔ (not in the list: used as is)")'
    blank = '"✖ Required"' if spec.required and spec.default is None else '"✔ (default)"'
    return f'=IF({ref}="",{blank},{_nested_if(pairs, final)})'


def _peril_row_check_formula(refs, list_ranges, input_cells):
    """First problem of a peril row ("" for an empty row, "✔" when the row is valid)."""
    folder = refs[FOLDER_KEY]
    pairs = [(f'{folder}=""', '"✖ Peril folder: required"')]
    for spec in PERIL_PARAMETER_SPECS:
        if spec.kind == "computed":
            continue
        ref = refs[spec.key]
        if spec.default is None:
            pairs.append((f'{ref}=""', f'"✖ {spec.label}: required"'))
            pairs.extend((condition, f'"✖ {spec.label}: {message}"')
                         for condition, message in _failures(spec, ref, refs, list_ranges))
        else:  # empty = default value
            pairs.extend((f'AND({ref}<>"",{condition})', f'"✖ {spec.label}: {message}"')
                         for condition, message in _failures(spec, ref, refs, list_ranges))
    empty_row = f'AND({folder}="",COUNTA({",".join(input_cells)})=0)'
    return f'=IF({empty_row},"",{_nested_if(pairs, chr(34) + "✔" + chr(34))})'


# ---------------------------------------------------------------------------- building

def _write_lists(workbook):
    """Hidden sheet with the allowed values; returns {key: absolute range}."""
    lists = workbook.create_sheet(LISTS_SHEET)
    lists.sheet_state = "hidden"
    ranges = {}
    column = 1
    for spec in (*RUN_SETTING_SPECS, *PERIL_PARAMETER_SPECS):
        if spec.kind != "choice":
            continue
        letter = get_column_letter(column)
        lists.cell(row=1, column=column, value=spec.key).font = Font(bold=True)
        for index, name in enumerate(spec.choices, start=2):
            lists.cell(row=index, column=column, value=name)
        ranges[spec.key] = f"{LISTS_SHEET}!${letter}$2:${letter}${len(spec.choices) + 1}"
        column += 1
    return ranges


def _validation(spec, list_ranges):
    return DataValidation(
        type="list",
        formula1=f"={list_ranges[spec.key]}",
        allow_blank=True,
        # free parameters: the list is a suggestion, any value can be typed
        showErrorMessage=spec.key not in FREE_PARAMETERS,
        errorTitle="Invalid value",
        error="Choose a value from the drop-down list.",
    )


def _status_colours(sheet, cells, first_cell):
    """Checks in green (✔) or red (✖): cells is a range, first_cell its top-left cell (relative reference)."""
    sheet.conditional_formatting.add(cells, FormulaRule(formula=[f'LEFT({first_cell},1)="✖"'], fill=_KO_FILL,
                                                        font=_KO_FONT, stopIfTrue=True))
    sheet.conditional_formatting.add(cells, FormulaRule(formula=[f'LEFT({first_cell},1)="✔"'], fill=_OK_FILL,
                                                        font=_OK_FONT))


README = (
    ("title", "MULTILINE – READ ME"),
    ("note", "One parameters.xlsx at the root of the input folder: the run settings (sheet Run) and one row per "
             "peril folder (sheet Perils). The tool reads the sheets Run and Perils only."),
    ("section", "1. Fill the workbook"),
    ("text", "Sheet Run: the run name, the number of simulated and catfile years, the previous year folders for the "
             "year-on-year analysis. Keep the defaults if unsure. The output folder is given in the command (part 3)."),
    ("text", "Sheet Perils: one row per peril folder: its folder (relative to the input folder), entity, peril, zone, "
             "currency, amount unit, target year, frequency and event IDs."),
    ("text", "Until the status at the top of both sheets shows ✔: each row shows its first problem in its Check "
             "cell."),
    ("section", "Colours and checks"),
    ("legend", "Yellow cell", "to fill (drop-down list when the cell has one)", _INPUT_FILL, None),
    ("legend", "Grey cell", "calculated, do not fill", _COMPUTED_FILL, None),
    ("legend", "Grey italic text", "example (Run: column Example; Perils: below the headers), never used", None,
     _EXAMPLE_FONT),
    ("legend", "✔", "the value is valid", _OK_FILL, _OK_FONT),
    ("legend", "✖", "to fix: the message says what is wrong", _KO_FILL, _KO_FONT),
    ("section", "2. Fill each peril folder (CSV files, any separator: , ; or tab)"),
    ("file", MISS_FACTORS_FILE, "LoBName, MissFactor: every LoB of the peril (this file marks a peril "
             "folder). A miss factor is the share of the peril events that do not hit the LoB."),
    ("file", CORRELATION_FILE, "correlation between the LoBs: LoB names in the first "
             "row and the first column"),
    ("file", SCENARIOS_FILE, "LoBName, Threshold, RP1, Loss_RP1, RP2, Loss_RP2, Limit: the two "
             "scenarios and the PML of each fitted LoB"),
    ("file", DISTRIBUTIONS_FILE, "LoBName, Distribution: the severity law of each fitted LoB"),
    ("file", CUSTOM_FILE, "Percentile + one column per custom LoB (percentile table)"),
    ("file", MAPPING_FILE, "optional, year-on-year: LoB_previous_year, LoB (LoBs renamed since "
             "the previous year)"),
    ("text", "Amounts are in the currency and the amount unit of the peril row. A LoB is either fitted (scenarios) "
             "or custom (table), never both. Keep the LoB names from one year to the next."),
    ("section", "3. Run the tool"),
    ("text", "Command prompt in the tool folder: python main.py path\\to\\inputs path\\to\\outputs calibration "
             "(full run), or decision-helper instead of calibration (which severity law for each LoB, no "
             "simulation). Each run writes a new folder <run name>_<date> in the output folder."),
    ("text", "Outputs (output folder of the run): report.html (open it first), catfiles/ (the ReMetrica catfiles), "
             "summary.xlsx, details/ (technical tables and the result report of each peril), logs/ (run.log, "
             "input_checks.csv: every error and warning)."),
    ("text", "Year-on-year analysis: next year, give the inputs_snapshot folder of this run as Previous year input "
             "folder (sheet Run)."),
)


def _build_readme_sheet(sheet):
    sheet.sheet_view.showGridLines = False
    sheet.column_dimensions["A"].width = 2
    sheet.column_dimensions["B"].width = 42
    sheet.column_dimensions["C"].width = 110
    row = 1
    for kind, *content in README:
        if kind == "title":
            for column in "BC":
                sheet[f"{column}{row}"].fill = _TITLE_FILL
            sheet[f"B{row}"] = content[0]
            sheet[f"B{row}"].font = _TITLE
        elif kind == "note":
            sheet[f"B{row}"] = content[0] + f" Template version {__version__}."
            sheet[f"B{row}"].font = _NOTE_FONT
            row += 1
        elif kind == "section":
            row += 1
            sheet[f"B{row}"] = content[0]
            sheet[f"B{row}"].font = Font(bold=True, size=12, color="00008F")
        elif kind == "text":
            sheet.merge_cells(f"B{row}:C{row}")
            sheet[f"B{row}"] = content[0]
            sheet[f"B{row}"].alignment = Alignment(wrap_text=True, vertical="top")
            sheet.row_dimensions[row].height = 30
        else:   # legend, file: two columns
            sheet[f"B{row}"], sheet[f"C{row}"] = content[0], content[1]
            sheet[f"C{row}"].alignment = Alignment(wrap_text=True, vertical="top")
            if kind == "file":
                sheet[f"B{row}"].font = Font(bold=True)
                sheet.row_dimensions[row].height = 30
            else:
                fill, font = content[2], content[3]
                if fill is not None:
                    sheet[f"B{row}"].fill = fill
                if font is not None:
                    sheet[f"B{row}"].font = font
            for column in "BC":
                sheet[f"{column}{row}"].border = _BORDER
        row += 1


def _title(sheet, title, note, first_column, last_column):
    for column in range(first_column, last_column + 1):
        sheet.cell(row=1, column=column).fill = _TITLE_FILL
    title_cell = sheet.cell(row=1, column=first_column, value=title)
    title_cell.font = _TITLE
    note_cell = sheet.cell(row=2, column=first_column, value=note)
    note_cell.font = _NOTE_FONT


def _build_run_sheet(sheet, values, list_ranges):
    specs = RUN_SETTING_SPECS
    last_row = RUN_FIRST_ROW + len(specs) - 1
    _title(sheet, "MULTILINE – RUN SETTINGS",
           f"Fill the yellow cells (drop-down lists where available); examples in grey. How to fill: sheet Read me. "
           f"Template version {__version__}.", 2, 8)
    failed = f'COUNTIF(G{RUN_FIRST_ROW}:G{last_row},"✖*")'
    sheet["B3"] = f'=IF({failed}=0,"✔ All checks OK","✖ "&{failed}&" check(s) to fix")'
    sheet["B3"].font = Font(bold=True, size=12)
    for col, header in enumerate(["key", "Section", "Parameter", "Value", "Unit", "Description", "Check", "Example"],
                                 start=1):
        cell = sheet.cell(row=RUN_FIRST_ROW - 1, column=col, value=header)
        cell.font, cell.fill, cell.border = Font(bold=True), _HEADER_FILL, _BORDER

    previous_section = None
    for index, spec in enumerate(specs):
        row = RUN_FIRST_ROW + index
        sheet.cell(row=row, column=1, value=spec.key)
        if spec.section != previous_section:
            sheet.cell(row=row, column=2, value=spec.section).font = _SECTION_FONT
            previous_section = spec.section
        sheet.cell(row=row, column=3, value=spec.label)
        value = values.get(spec.key, spec.default)
        value_cell = sheet.cell(row=row, column=4, value=str(value) if isinstance(value, Path) else value)
        value_cell.fill = _INPUT_FILL
        if spec.kind == "int":
            value_cell.number_format = "#,##0"
        sheet.cell(row=row, column=5, value=spec.unit)
        sheet.cell(row=row, column=6, value=spec.description)
        sheet.cell(row=row, column=7, value=_run_check_formula(spec, f"D{row}", list_ranges))
        sheet.cell(row=row, column=8, value=EXAMPLES.get(spec.key)).font = _EXAMPLE_FONT
        for col in range(2, 9):
            sheet.cell(row=row, column=col).border = _BORDER
            sheet.cell(row=row, column=col).alignment = Alignment(vertical="center", wrap_text=col == 6)
        if spec.kind == "choice":
            validation = _validation(spec, list_ranges)
            validation.add(value_cell)
            sheet.add_data_validation(validation)

    sheet.column_dimensions["A"].hidden = True
    for col, width in zip("BCDEFGH", (16, 26, 30, 14, 70, 30, 40)):
        sheet.column_dimensions[col].width = width
    _status_colours(sheet, f"G{RUN_FIRST_ROW}:G{last_row}", f"G{RUN_FIRST_ROW}")
    _status_colours(sheet, "B3", "B3")
    sheet.freeze_panes = f"A{RUN_FIRST_ROW}"


def _peril_columns():
    """[(key, label, description, spec or None)] of the Perils sheet, left to right."""
    columns = [(FOLDER_KEY, "Peril folder", "Folder of the peril CSV files, relative to the input folder.", None)]
    for spec in PERIL_PARAMETER_SPECS:
        label = f"{spec.label} ({spec.unit})" if spec.unit else spec.label
        columns.append((spec.key, label, spec.description, spec))
    columns.append((CHECK_KEY, "Check", "First problem of the row (✔ when the row is valid).", None))
    return columns


def _build_perils_sheet(sheet, perils, list_ranges):
    columns = _peril_columns()
    letters = {key: get_column_letter(index) for index, (key, *_rest) in enumerate(columns, start=1)}
    n_rows = len(perils) + PERILS_BLANK_ROWS
    last_row = PERILS_FIRST_ROW + n_rows - 1
    check = letters[CHECK_KEY]

    _title(sheet, "MULTILINE – PERILS",
           f"One row per peril folder. Fill the yellow cells (example in grey below each header); grey cells are "
           f"calculated. How to fill: sheet Read me. Template version {__version__}.", 1, len(columns))
    failed = f'COUNTIF({check}{PERILS_FIRST_ROW}:{check}{last_row},"✖*")'
    filled = f'COUNTIF({check}{PERILS_FIRST_ROW}:{check}{last_row},"✔")'
    sheet["A3"] = (f'=IF({failed}=0,"✔ All checks OK ("&{filled}&" peril(s))",'
                   f'"✖ "&{failed}&" peril row(s) to fix")')
    sheet["A3"].font = Font(bold=True, size=12)

    for index, (key, label, description, spec) in enumerate(columns, start=1):
        sheet.cell(row=PERILS_KEY_ROW, column=index, value=key)
        header = sheet.cell(row=PERILS_KEY_ROW + 1, column=index, value=label)
        header.font, header.fill, header.border = Font(bold=True), _HEADER_FILL, _BORDER
        header.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        example = EXAMPLES.get(key)
        note = sheet.cell(row=PERILS_KEY_ROW + 2, column=index,
                          value=description + (f"\nExample: {example}" if example else ""))
        note.font = Font(italic=True, size=9, color="595959")
        note.alignment = Alignment(vertical="top", wrap_text=True)
        note.border = _BORDER
        sheet.column_dimensions[get_column_letter(index)].width = 40 if key == CHECK_KEY else 20
    sheet.row_dimensions[PERILS_KEY_ROW].hidden = True
    sheet.row_dimensions[PERILS_KEY_ROW + 2].height = 90

    input_keys = [key for key, *_r, spec in columns if key != CHECK_KEY and (spec is None or spec.kind != "computed")]
    for offset in range(n_rows):
        row = PERILS_FIRST_ROW + offset
        values = perils[offset] if offset < len(perils) else {}
        refs = {key: f"{letters[key]}{row}" for key in letters}
        for key, _label, _description, spec in columns:
            cell = sheet[refs[key]]
            cell.border = _BORDER
            if key == CHECK_KEY:
                input_cells = [refs[k] for k in input_keys]
                cell.value = _peril_row_check_formula(refs, list_ranges, input_cells)
            elif spec is not None and spec.kind == "computed":
                cell.value = spec.formula.format(**refs)
                cell.fill = _COMPUTED_FILL
            else:
                value = values.get(key)
                cell.value = str(value) if isinstance(value, Path) else value
                cell.fill = _INPUT_FILL
                if spec is not None and spec.kind == "int":
                    cell.number_format = "#,##0" if "event" in key else "0"

    first, last = PERILS_FIRST_ROW, last_row
    for key, _label, _description, spec in columns:
        if spec is not None and spec.kind == "choice":
            validation = _validation(spec, list_ranges)
            validation.add(f"{letters[key]}{first}:{letters[key]}{last}")
            sheet.add_data_validation(validation)
    _status_colours(sheet, f"{check}{first}:{check}{last}", f"{check}{first}")
    _status_colours(sheet, "A3", "A3")
    sheet.freeze_panes = f"B{PERILS_FIRST_ROW}"


def build_parameters_workbook(path, run_values=None, perils=None):
    """Write parameters.xlsx.

    run_values: {key: value} of the Run sheet (defaults otherwise).
    perils    : list of {key: value} rows of the Perils sheet, "folder" included.
    """
    workbook = Workbook()
    readme_sheet = workbook.active
    readme_sheet.title = README_SHEET
    _build_readme_sheet(readme_sheet)
    run_sheet = workbook.create_sheet(RUN_SHEET)
    perils_sheet = workbook.create_sheet(PERILS_SHEET)
    list_ranges = _write_lists(workbook)
    _build_run_sheet(run_sheet, run_values or {}, list_ranges)
    _build_perils_sheet(perils_sheet, list(perils or []), list_ranges)
    workbook.active = 2 if perils else 0     # a filled workbook opens on Perils, the template on Read me
    workbook.calculation.fullCalcOnLoad = True
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)


# ---------------------------------------------------------------------------- reading

def _clean(value):
    if isinstance(value, str):
        return value.strip() or None
    return value


def read_parameters_workbook(path):
    """Read parameters.xlsx.

    Returns (run values {key: value}, perils [(Excel row number, {key: value})]).
    Empty cells give None; fully empty peril rows are skipped. Raises if the file cannot
    be opened or misses a sheet.
    """
    workbook = load_workbook(path, data_only=True, read_only=True)
    try:
        for name in (RUN_SHEET, PERILS_SHEET):
            if name not in workbook.sheetnames:
                raise ValueError(f"sheet '{name}' not found")
        run_values = {}
        for row in workbook[RUN_SHEET].iter_rows(min_col=1, max_col=4, values_only=True):
            key = row[0]
            if isinstance(key, str) and key.strip() and key.strip() != "key":
                run_values[key.strip()] = _clean(row[3])

        rows = list(workbook[PERILS_SHEET].iter_rows(min_row=PERILS_KEY_ROW, values_only=True))
        keys = [key.strip() if isinstance(key, str) else None for key in (rows[0] if rows else ())]
        ignored = {None, CHECK_KEY} | {spec.key for spec in PERIL_PARAMETER_SPECS if spec.kind == "computed"}
        perils = []
        for offset, row in enumerate(rows[PERILS_FIRST_ROW - PERILS_KEY_ROW:]):
            values = {key: _clean(value) for key, value in zip(keys, row) if key not in ignored}
            if any(value is not None for value in values.values()):
                perils.append((PERILS_FIRST_ROW + offset, values))
        return run_values, perils
    finally:
        workbook.close()


def read_parameters_values(path):
    """(run values, [peril rows]) of parameters.xlsx without its empty cells: what
    build_parameters_workbook takes to write the file again."""
    run_values, perils = read_parameters_workbook(path)
    return ({key: value for key, value in run_values.items() if value is not None},
            [{key: value for key, value in row.items() if value is not None} for _, row in perils])
