"""Inputs of the previous year (N-1) for the year-on-year analysis (docs/yoy.md).

The previous year folder (cell "Previous year input folder" of the Run sheet) is read with the
same readers and checks as the N inputs. It must be in the current format (parameters.xlsx +
peril folders): a legacy folder is converted once with convert_r_inputs.py (no legacy
format in the year-on-year analysis). Then, for each N peril:

* its N-1 peril is found by entity and peril (codes), the zone deciding between several;
* the renamed LoBs are read in the optional file LoB_mapping_previous_year.csv of the N peril
  folder (columns LoB_previous_year;LoB, one row per renamed LoB, no split or merge) and the N-1
  LoBs take their N names;
* the N-1 amounts are converted to the amount unit of N; a different currency stops the
  year-on-year analysis of the peril (no conversion rate in the model).

Nothing here blocks or changes the N run: the problems go to their own logs (one per N peril,
one for the run) and a peril with a year-on-year error simply has no year-on-year analysis.
"""

from dataclasses import dataclass, field, replace
from pathlib import Path

from multiline.common.issues import IssueLog
from multiline.common.layout import (CATFILES_DIR, MAPPING_FILE, MISS_FACTORS_FILE, PARAMETERS_FILE, SNAPSHOT_DIR,
                                     STEC_TABLE, table_path)
from multiline.common.model import Scenario
from multiline.downsizing.catfile import CATFILE_KEY_COLUMNS
from multiline.inputs.checks import catfile_name
from multiline.inputs.csv_format import CsvFormatError, read_csv_table
from multiline.inputs.reading import (find_peril_dirs, load_perils, normalise_header, read_parameters,
                                      read_run_settings)

MAPPING_COLUMNS = {"previous": ("lobpreviousyear", "previouslob", "lobn1"), "current": ("lob", "lobname")}
PREVIOUS_YEAR = "previous year"
RUN_SHEET_CELL = f"{PARAMETERS_FILE} (sheet Run) - cell 'Previous year input folder'"
OUTPUTS_CELL = f"{PARAMETERS_FILE} (sheet Run) - cell 'Previous year output folder'"
CATFILE_HEADER = tuple(column.upper() for column in CATFILE_KEY_COLUMNS)   # compared in upper case
CONVERT_HINT = ("convert the folder once to the current format: "
                "python convert_r_inputs.py <previous year folder> <new folder> (in the tool folder)")

# Value of one amount unit, to convert the N-1 amounts to the unit of N
UNIT_VALUES = {"Units": 1.0, "Thousands": 1e3, "Millions": 1e6}


@dataclass
class PreviousYearPeril:
    """N-1 inputs of one N peril, ready to be compared with N: LoBs under their N names,
    amounts in the unit of N."""

    name: str                      # N-1 peril name (folder relative to the previous year folder)
    peril: object                  # PerilInputs of N-1, LoBs renamed, amounts converted
    renamed: dict                  # N LoB name -> N-1 LoB name, for the renamed LoBs only
    unit_factor: float             # N-1 amount x unit_factor = amount in the unit of N
    simulated_years: int           # run settings of N-1 (Run sheet of its parameters.xlsx; step 0b)
    catfile_years: int
    published: Path = None         # catfile of the previous year run (published figures, step 0a)
    published_name: str = None     # its path relative to the previous year output folder (shown in the outputs)
    published_report: Path = None  # details/stec.csv of the previous year run, to check the catfile against


@dataclass
class PreviousYearInputs:
    """Inputs read from the previous year folder, matched with the N perils."""
    folder: Path = None
    settings: object = None                              # RunSettings of the previous year
    perils: dict = field(default_factory=dict)          # N peril name -> PreviousYearPeril
    logs: dict = field(default_factory=dict)            # N peril name -> IssueLog (year-on-year problems)
    run_log: IssueLog = field(default_factory=IssueLog)  # problems of the folder, unmatched N-1 perils
    previous: dict = field(default_factory=dict)        # N-1 peril name -> (PerilInputs or None, IssueLog)

    @property
    def has_errors(self):
        return self.run_log.has_errors or any(log.has_errors for log in self.logs.values())


def load_previous_year(settings, perils, inputs_dir):
    """Read the previous year folder and match it with the N perils.

    perils: {N peril name: (PerilInputs or None, IssueLog)}, as load_perils returns. Only the N
    perils read without error are matched. Returns PreviousYearInputs (None when no previous year
    folder is set).
    """
    folder = settings.previous_year_inputs
    if folder is None:
        return None
    result = PreviousYearInputs(folder=Path(folder))
    result.logs = {name: IssueLog() for name, (peril, _) in perils.items() if peril is not None}
    if not _read_folder(result, Path(inputs_dir)):
        for log in result.logs.values():
            log.error("YOY-FOLDER", "no year-on-year analysis: the previous year folder cannot be used",
                      RUN_SHEET_CELL, hint="see the run errors (peril '(run)' in input_checks.csv)")
        return result
    matches = match_perils(perils, result.previous, result.logs, result.run_log)
    for name, previous_name in matches.items():
        log = result.logs[name]
        current = perils[name][0]
        previous = result.previous[previous_name][0]
        prepared = prepare_previous_peril(current, previous, previous_name, log)
        if prepared is None:
            continue
        prepared.simulated_years = result.settings.simulated_years
        prepared.catfile_years = result.settings.catfile_years
        result.perils[name] = prepared
    find_published(result, settings)
    return result


# ------------------------------------------------------------------ published figures (step 0a)

def previous_outputs_folder(settings):
    """Output folder of the previous year run: the Run sheet cell, else the run folder when the previous
    year input folder is the inputs_snapshot of a run; None when unknown."""
    if settings.previous_year_outputs is not None:
        return Path(settings.previous_year_outputs)
    folder = Path(settings.previous_year_inputs)
    return folder.parent if folder.name == SNAPSHOT_DIR else None


def catfile_header(path):
    """LoB columns of a ReMetrica catfile (header Model_ID, YEAR, EVENTID, LoBs..., any case: R wrote Year
    and EventID), None if the CSV file is not a catfile."""
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as handle:
            line = handle.readline()
    except OSError:
        return None
    cells = [cell.strip().strip('"') for cell in line.strip().split(",")]
    is_catfile = len(cells) > 3 and tuple(cell.upper() for cell in cells[:3]) == CATFILE_HEADER
    return tuple(cells[3:]) if is_catfile else None


def find_published(result, settings):
    """Catfile of each matched peril in the previous year output folder (PreviousYearPeril.published).

    The catfile written by the tool (catfiles/<catfile name>) is taken first; otherwise the only
    catfile of the folder whose LoB columns are those of the previous year peril and whose name holds
    its entity and peril codes (e.g. a catfile written by another tool). Not found or ambiguous: a
    warning, the analysis starts at step 0b.
    """
    if not result.perils:
        return
    folder = previous_outputs_folder(settings)
    if folder is None:
        result.run_log.warning("YOY-PUBLISHED", "no previous year output folder: the published figures (step 0a) "
                               "are not shown", OUTPUTS_CELL, hint="give the output folder of the previous year run "
                               "(or give its inputs_snapshot as previous year input folder)")
        return
    if not folder.is_dir():
        result.run_log.warning("YOY-PUBLISHED", f"previous year output folder not found: {folder}; the published "
                               "figures (step 0a) are not shown", OUTPUTS_CELL)
        return
    catfiles = None             # {path: LoB columns} of every catfile of the folder, read when first needed
    for name, matched in result.perils.items():
        previous = result.previous[matched.name][0]
        expected = folder / CATFILES_DIR / catfile_name(previous.parameters)
        lobs = set(previous.lobs)
        if expected.is_file() and set(catfile_header(expected) or ()) == lobs:
            found = [expected]
        else:
            if catfiles is None:
                catfiles = {path: columns for path in sorted(folder.rglob("*.csv"))
                            if SNAPSHOT_DIR not in path.relative_to(folder).parts
                            and (columns := catfile_header(path)) is not None}
            codes = {previous.parameters.entity_code, previous.parameters.peril_code}
            found = [path for path, columns in catfiles.items()
                     if set(columns) == lobs and codes <= set(path.stem.split("_"))]
        log = result.logs[name]
        if len(found) == 1:
            matched.published = found[0]
            matched.published_name = found[0].relative_to(folder).as_posix()
            report = table_path(folder, STEC_TABLE)
            matched.published_report = report if found[0] == expected and report.is_file() else None
        elif not found:
            log.warning("YOY-PUBLISHED", f"no catfile of the previous year peril {matched.name} in {folder}: the "
                        "published figures (step 0a) are not shown", OUTPUTS_CELL,
                        hint=f"expected {expected.relative_to(folder).as_posix()}, or a catfile with the LoB "
                             f"columns {', '.join(sorted(lobs))}")
        else:
            log.warning("YOY-PUBLISHED", f"several catfiles of the previous year peril {matched.name}: "
                        f"{', '.join(path.relative_to(folder).as_posix() for path in found)}; the published "
                        "figures (step 0a) are not shown", OUTPUTS_CELL, hint="keep one catfile per peril")


# ------------------------------------------------------------------ folder

def _read_folder(result, inputs_dir):
    """Read every N-1 peril into result.previous. False when the folder cannot be used at all."""
    folder, log = result.folder, result.run_log
    if not folder.is_dir():
        log.error("YOY-FOLDER", f"previous year folder not found: {folder}", RUN_SHEET_CELL,
                  hint="give the input folder of the previous year, absolute or relative to the input folder")
        return False
    if folder.resolve() == inputs_dir.resolve():
        log.warning("YOY-FOLDER", "the previous year folder is the input folder itself: every effect is 0",
                    RUN_SHEET_CELL)
    workbook_log = IssueLog()
    workbook = read_parameters(folder, workbook_log)
    if workbook is not None and not workbook.found:
        log.error("YOY-FOLDER", f"the previous year folder has no {PARAMETERS_FILE} (legacy format?)",
                  RUN_SHEET_CELL, hint=CONVERT_HINT)
        return False
    previous_settings = read_run_settings(folder, workbook_log, workbook) if workbook is not None else None
    _copy_issues(workbook_log, log, f"previous year {PARAMETERS_FILE}")
    if workbook is None or previous_settings is None:
        log.error("YOY-FOLDER", f"the {PARAMETERS_FILE} of the previous year folder cannot be read", RUN_SHEET_CELL,
                  hint=f"fix the previous year {PARAMETERS_FILE} (errors above)")
        return False
    result.settings = previous_settings
    peril_dirs = find_peril_dirs(folder)
    if not peril_dirs:
        log.error("YOY-FOLDER", f"no peril folder found in the previous year folder {folder}", RUN_SHEET_CELL,
                  hint=f"a peril folder holds {MISS_FACTORS_FILE} and is listed in the Perils sheet")
        return False
    sheet_log = IssueLog()
    result.previous = load_perils(folder, peril_dirs, previous_settings, workbook, sheet_log)
    _copy_issues(sheet_log, log, f"previous year {PARAMETERS_FILE}", errors_as_warnings=True)
    return True


def _copy_issues(source, target, prefix, errors_as_warnings=False):
    for issue in source.issues:
        file = f"{prefix}: {issue.file}" if issue.file else prefix
        add = target.warning if errors_as_warnings or issue.severity == "WARNING" else target.error
        add(issue.code, issue.message, file, issue.location, issue.hint)


# ------------------------------------------------------------------ perils

def _key(peril):
    return peril.parameters.entity_code, peril.parameters.peril_code


def _label(peril):
    p = peril.parameters
    return f"{p.entity} / {p.peril} / {p.zone}"


def match_perils(perils, previous, logs, run_log):
    """{N peril name: N-1 peril name}, matched by entity and peril, the zone deciding between several.

    Every N peril read without error gets a message when it has no N-1 peril; N-1 perils without
    N peril are listed in run_log.
    """
    candidates = {}
    for name, (peril, _) in previous.items():
        if peril is not None:
            candidates.setdefault(_key(peril), []).append(name)
    matches = {}
    for name, (peril, _) in perils.items():
        if peril is None:
            continue
        found = candidates.get(_key(peril), [])
        if len(found) > 1:
            zone = peril.parameters.zone_code
            found = [other for other in found if previous[other][0].parameters.zone_code == zone]
        if len(found) == 1:
            matches[name] = found[0]
        elif not found:
            failed = [other for other, (inputs, _) in previous.items() if inputs is None]
            hint = (f"previous year perils with errors (not matched): {', '.join(failed)}" if failed
                    else "a new peril has no year-on-year analysis")
            logs[name].warning("YOY-PERIL-MATCH", f"no previous year peril {_label(peril)}: no year-on-year "
                               "analysis for this peril", hint=hint)
        else:
            logs[name].error("YOY-PERIL-MATCH", f"several previous year perils {_label(peril)}: "
                             f"{', '.join(found)}", hint="keep one peril folder per entity, peril and zone")
    used = {}
    for name, previous_name in matches.items():
        used.setdefault(previous_name, []).append(name)
    for previous_name, names in used.items():
        if len(names) > 1:
            for name in names:
                logs[name].error("YOY-PERIL-MATCH", f"previous year peril '{previous_name}' matches several perils: "
                                 f"{', '.join(names)}", hint="give each peril its own zone")
                del matches[name]
    for previous_name, (peril, _) in previous.items():
        if peril is not None and previous_name not in used:
            run_log.warning("YOY-PERIL-MATCH", f"previous year peril '{previous_name}' ({_label(peril)}) has no "
                            "peril in N: not in the year-on-year analysis", PREVIOUS_YEAR)
    for previous_name, (peril, log) in previous.items():
        if peril is None:
            shown = "; ".join(issue.describe() for issue in log.errors[:3])
            more = f" (+{len(log.errors) - 3} more)" if len(log.errors) > 3 else ""
            run_log.error("YOY-PREVIOUS-INPUTS", f"previous year peril '{previous_name}' not in the year-on-year "
                          f"analysis, {len(log.errors)} input error(s): {shown}{more}", PREVIOUS_YEAR,
                          hint=f"fix the previous year inputs (all errors in input_checks.csv, peril "
                               f"'{PREVIOUS_YEAR}/{previous_name}')")
    return matches


def prepare_previous_peril(current, previous, previous_name, log):
    """N-1 inputs under the N LoB names and in the N amount unit; None (with an error) when the
    peril has no year-on-year analysis."""
    p, q = current.parameters, previous.parameters
    if q.currency_code != p.currency_code:
        log.error("YOY-CURRENCY", f"currency {q.currency} in the previous year, {p.currency} in N: no year-on-year "
                  "analysis for this peril (no conversion rate in the model)", hint="give both years in one currency")
        return None
    if q.target_year >= p.target_year:
        log.warning("YOY-TARGET-YEAR", f"target year {q.target_year} in the previous year, {p.target_year} in N",
                    hint="check the previous year folder")
    renames = read_lob_mapping(current, previous, log)
    if renames is None:
        return None
    factor = UNIT_VALUES[q.amount_unit] / UNIT_VALUES[p.amount_unit]
    peril = convert_amounts(rename_lobs(previous, renames), factor)
    renamed = {new: old for old, new in renames.items() if old != new}
    check_undeclared_renames(current, peril, log)
    return PreviousYearPeril(previous_name, peril, renamed, factor, None, None)


def check_undeclared_renames(current, previous, log):
    """Warning YOY-RENAME when LoBs disappear and others appear in the same peril: a rename not declared
    in the mapping file would be shown as a LoB removed (step 1) and a LoB added (step 9), its other
    changes not isolated at steps 2 to 8 (previous: N-1 inputs under the N names)."""
    removed = sorted(name for name in previous.lobs if name not in current.lobs)
    added = sorted(name for name in current.lobs if name not in previous.lobs)
    if removed and added:
        log.warning("YOY-RENAME", f"LoB(s) of the previous year absent from N: {', '.join(removed)}; LoB(s) of N "
                    f"absent from the previous year: {', '.join(added)}. If a LoB was renamed, it is shown as removed "
                    "(step 1) and added (step 9) and its changes are not isolated", MAPPING_FILE,
                    hint="keep the LoB names from one year to the next; declare a rename in "
                         f"{MAPPING_FILE} (columns LoB_previous_year, LoB)")


# ------------------------------------------------------------------ LoB mapping

def read_lob_mapping(current, previous, log):
    """{N-1 LoB name: N LoB name} of the renamed LoBs (empty without mapping file); None on error."""
    path = Path(current.folder) / MAPPING_FILE
    if not path.is_file():
        return {}
    try:
        table, _ = read_csv_table(path)
    except (CsvFormatError, OSError) as error:
        log.error("YOY-MAPPING", f"cannot read the file ({error})", MAPPING_FILE)
        return None
    found = {normalise_header(column): column for column in table.columns}
    columns = {}
    for key, spellings in MAPPING_COLUMNS.items():
        columns[key] = next((found[s] for s in spellings if s in found), None)
    if None in columns.values():
        log.error("YOY-MAPPING", "the file needs the columns LoB_previous_year and LoB", MAPPING_FILE,
                  hint="one row per renamed LoB: name in the previous year; name in N")
        return None

    errors_before = len(log.errors)
    renames, targets = {}, {}
    previous_lobs, current_lobs = set(previous.lobs), set(current.lobs)
    for index, row in table.iterrows():
        line = f"line {index + 2}"
        old, new = row[columns["previous"]].strip(), row[columns["current"]].strip()
        if not old or not new:
            log.error("YOY-MAPPING", "empty LoB name", MAPPING_FILE, line)
            continue
        if old not in previous_lobs:
            log.error("YOY-MAPPING", f"LoB '{old}' is not a LoB of the previous year", MAPPING_FILE, line,
                      hint=f"previous year LoBs: {', '.join(sorted(previous_lobs))}")
            continue
        if new not in current_lobs:
            log.error("YOY-MAPPING", f"LoB '{new}' is not a LoB of N", MAPPING_FILE, line,
                      hint=f"LoBs of N: {', '.join(sorted(current_lobs))}")
            continue
        if old in renames:
            log.error("YOY-MAPPING", f"previous year LoB '{old}' mapped more than once: a LoB split is not "
                      "handled", MAPPING_FILE, line, hint="keep one row per renamed LoB")
            continue
        if new in targets:
            log.error("YOY-MAPPING", f"LoB '{new}' mapped from more than one previous year LoB "
                      f"('{targets[new]}', '{old}'): a LoB merge is not handled", MAPPING_FILE, line,
                      hint="keep one row per renamed LoB")
            continue
        if old == new:
            log.warning("YOY-MAPPING", f"LoB '{old}' mapped to itself: the row is not needed", MAPPING_FILE, line)
        renames[old], targets[new] = new, old
    for old, new in renames.items():
        if new in previous_lobs and new not in renames:
            log.error("YOY-MAPPING", f"previous year LoB '{old}' renamed to '{new}', which is also a LoB of the "
                      "previous year: a LoB merge is not handled", MAPPING_FILE,
                      hint=f"map '{new}' of the previous year too, or remove the row of '{old}'")
    return None if len(log.errors) > errors_before else renames


def rename_lobs(peril, renames):
    """Copy of a PerilInputs with its LoBs renamed ({old: new}), LoBs and correlation sorted by name."""
    if not any(old != new for old, new in renames.items()):
        return peril
    name = {lob: renames.get(lob, lob) for lob in peril.lobs}
    lobs = {name[lob]: replace(inputs, name=name[lob]) for lob, inputs in peril.lobs.items()}
    lobs = dict(sorted(lobs.items()))
    correlation = peril.correlation.rename(index=name, columns=name)
    correlation = correlation.loc[list(lobs), list(lobs)]
    input_order = [name.get(lob, lob) for lob in peril.input_order] if peril.input_order else peril.input_order
    return replace(peril, lobs=lobs, correlation=correlation, input_order=input_order)


# ------------------------------------------------------------------ amount unit

def convert_amounts(peril, factor):
    """Copy of a PerilInputs with every amount multiplied by factor (thresholds, losses, PML)."""
    if factor == 1:
        return peril
    lobs = {}
    for name, lob in peril.lobs.items():
        if lob.is_custom:
            lobs[name] = replace(lob, custom_losses=lob.custom_losses * factor)
        else:
            s = lob.scenario
            lobs[name] = replace(lob, scenario=Scenario(s.threshold * factor, s.return_period_1, s.loss_1 * factor,
                                                        s.return_period_2, s.loss_2 * factor, s.pml * factor))
    return replace(peril, lobs=lobs)
