"""Run orchestration: read and check the inputs of every peril, calibrate, simulate and
downsize them, and write the outputs.

A peril with an input error, whose chosen severity law cannot be fitted, or whose catfile
cannot be written, is reported and skipped; the other perils go on. The perils are
simulated in parallel (multiline.run.parallel) and the simulation of a peril is released once its
outputs are written (multiline.run.peril).
"""

import csv
import logging
import shutil
from datetime import datetime
from pathlib import Path

from multiline import __version__
from multiline.common.issues import IssueLog
from multiline.common.layout import (CATFILES_DIR, CHECKS_FILE, CURVES_TABLE, DETAILS_DIR, ENTITY_REPORTS_DIR,
                                     EXCEL_REPORT_FILE, MISS_FACTORS_FILE, REPORT_FILE, RUN_LOG_FILE, SNAPSHOT_DIR,
                                     SUMMARY_FILE, peril_details_dir, table_path)
from multiline.common.logs import close_logging, get_logger, log_issues, setup_logging
from multiline.common.model import SIMULATION_SEED
from multiline.inputs.checks import catfile_name as checks_catfile_name, peril_status
from multiline.inputs.reading import find_peril_dirs, load_perils, read_parameters, read_run_settings
from multiline.reporting.reports import write_reports
from multiline.reporting.summary import write_summary
from multiline.reporting.tables import full_size_catfile_name, write_run_tables
from multiline.reporting.yoy_tables import YOY_COLUMNS, yoy_summary_rows
from multiline.run.parallel import simulate_perils
from multiline.severity.fitting import calibrate_peril, describe_lob
from multiline.yoy.previous_year import PREVIOUS_YEAR, load_previous_year

WINDOWS_MAX_PATH = 259     # longest file path Windows accepts by default (260 with the terminating null)


def resolve_output_dir(outputs_dir, settings, now=None, suffix=None):
    """Run folder: <output folder of the command>/<run name>[_<suffix>]_<timestamp>."""
    now = now or datetime.now()
    run_name = settings.run_name if settings else "run"
    name = f"{run_name}_{suffix}" if suffix else run_name
    return Path(outputs_dir) / f"{name}_{now:%Y%m%d_%H%M%S}"


def run_folder(outputs_dir, run_dir, settings, now=None, suffix=None):
    """run_dir when given (exact run folder, used by the tests), else a new dated folder in outputs_dir."""
    return Path(run_dir) if run_dir else resolve_output_dir(outputs_dir, settings, now, suffix)


def excluded_from_snapshot(inputs_dir, output_dir):
    """Folders never copied into the inputs snapshot: the run folder and, when the output folder
    is inside the input folder, the output folder itself (it holds the previous runs)."""
    inputs_dir, output_dir = Path(inputs_dir).resolve(), Path(output_dir).resolve()
    excluded = {output_dir}
    if inputs_dir in output_dir.parent.parents:
        excluded.add(output_dir.parent)
    return excluded


def snapshot_paths(inputs_dir, output_dir):
    """Paths of the inputs snapshot (copy of every input file)."""
    inputs_dir, output_dir = Path(inputs_dir), Path(output_dir)
    excluded = excluded_from_snapshot(inputs_dir, output_dir)
    return [output_dir / SNAPSHOT_DIR / path.relative_to(inputs_dir) for path in inputs_dir.rglob("*")
            if path.is_file() and not path.name.startswith("~$")
            and not any(folder in path.resolve().parents for folder in excluded)]


def peril_output_paths(output_dir, name, peril):
    """Longest paths among the files written for a peril (catfiles, report)."""
    folder = peril_details_dir(Path(output_dir), name)
    parameters = peril.parameters
    return [Path(output_dir) / CATFILES_DIR / checks_catfile_name(parameters),
            folder / full_size_catfile_name(parameters), folder / EXCEL_REPORT_FILE]


def check_path_lengths(paths, log, what):
    """Warning RUN-PATH-LENGTH when a path is longer than Windows accepts by default."""
    long_paths = sorted((str(path) for path in paths if len(str(path)) > WINDOWS_MAX_PATH), key=len)
    if long_paths:
        log.warning("RUN-PATH-LENGTH", f"{len(long_paths)} {what} path(s) longer than {WINDOWS_MAX_PATH} "
                    f"characters (longest: {len(long_paths[-1])}, {long_paths[-1]})", what,
                    hint="Windows may refuse to write them: give a shorter output folder in the command, or "
                         "use shorter folder names")
    return bool(long_paths)


def snapshot_inputs(inputs_dir, output_dir):
    """Copy the input folder into the outputs (traceability, future year-on-year analysis)."""
    excluded = excluded_from_snapshot(inputs_dir, output_dir)
    output_dir = output_dir.resolve()

    def ignore(folder, names):
        return [name for name in names if (Path(folder) / name).resolve() in excluded or name.startswith("~$")]

    shutil.copytree(inputs_dir, output_dir / SNAPSHOT_DIR, ignore=ignore)


def write_tables(output_dir, perils, details, run_log, logger):
    """The tables of details/, rows of every downsized peril in the order of the perils; a table that
    cannot be written is an error of the run (OUT-TABLES), the catfiles and reports are not affected."""
    peril_rows = [(perils[name][0].parameters.entity, name, details[name]["tables"])
                  for name in perils if "tables" in details.get(name, {})]
    if not peril_rows:
        return
    try:
        write_run_tables(output_dir, peril_rows, YOY_COLUMNS)
    except OSError as error:
        run_log.error("OUT-TABLES", f"tables of {DETAILS_DIR}/ not written: {error}", DETAILS_DIR,
                      hint="close the files open in another program and check the free disk space")
        logger.error(f"Tables of {DETAILS_DIR}/ not written: {error}")


def write_issues(path, run_log, perils, previous_year=None):
    """input_checks.csv: run issues, peril issues, then the year-on-year issues (previous_year:
    PreviousYearInputs or None): of the run, of each N peril, of each previous year peril."""
    rows = [("(run)", run_log)] + [(name, log) for name, (_, log) in perils.items()]
    if previous_year is not None:
        rows.append(("(run)", previous_year.run_log))
        rows += list(previous_year.logs.items())
        rows += [(f"{PREVIOUS_YEAR}/{name}", log) for name, (_, log) in previous_year.previous.items()]
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["peril", "severity", "code", "file", "location", "message", "hint"])
        for name, log in rows:
            for issue in log.issues:
                writer.writerow([name, issue.severity, issue.code, issue.file, issue.location, issue.message,
                                 issue.hint])


def nested_previous_year(inputs_dir, settings):
    """The previous year folder when it lies inside the input folder (its perils are not N perils)."""
    folder = settings.previous_year_inputs if settings else None
    if folder is None:
        return None
    folder, inputs_dir = Path(folder).resolve(), Path(inputs_dir).resolve()
    return folder if inputs_dir in folder.parents else None


def yoy_failures(previous_year):
    """(where, issue) of every year-on-year error, for the summary at the end of the run: the reason
    why the year-on-year analysis of a peril (or of the whole run) could not be done."""
    failures = [("year-on-year", issue) for issue in previous_year.run_log.errors]
    failures += [(name, issue) for name, log in previous_year.logs.items() for issue in log.errors
                 if not (issue.code == "YOY-FOLDER" and previous_year.run_log.codes("ERROR") >= {"YOY-FOLDER"})]
    return failures


def read_previous_year(settings, perils, inputs_dir, logger):
    """Read and match the previous year inputs (year-on-year analysis); None without previous year folder."""
    if settings.previous_year_inputs is None:
        return None
    logger.info("")
    logger.info(f"Reading the previous year folder (year-on-year analysis): {settings.previous_year_inputs}")
    previous_year = load_previous_year(settings, perils, inputs_dir)
    log_issues(logger, "year-on-year", previous_year.run_log)
    for name, (peril, log) in previous_year.previous.items():
        status = "read" if peril is not None else "ERROR"
        # A previous year peril read without problem: run.log only (the console shows the problems)
        level = logging.DEBUG if peril is not None and not log.issues else logging.INFO
        logger.log(level, f"- {PREVIOUS_YEAR}/{name}: {status} ({counts(log)})")
        for issue in log.errors:
            logger.error(f"{PREVIOUS_YEAR}/{name}: {issue.describe()}")
    for name, log in previous_year.logs.items():
        matched = previous_year.perils.get(name)
        if matched is not None:
            detail = f"previous year peril {matched.name}"
            notes = []
            if matched.renamed:
                notes.append(f"{len(matched.renamed)} renamed LoB(s)")
            if matched.unit_factor != 1:
                notes.append(f"amounts x {matched.unit_factor:g} (unit of N)")
            # Console: only the perils matched with something to know (another name, renamed LoBs,
            # another amount unit); a plain match goes to run.log
            plain = matched.name == name and not notes
            logger.log(logging.DEBUG if plain else logging.INFO, f"- {name}: " + ", ".join([detail] + notes))
        else:
            logger.info(f"- {name}: no year-on-year analysis")
        log_issues(logger, name, log)
    return previous_year


UNEXPECTED_ERROR_EXIT_CODE = 2


def counts(log):
    """'2 error(s), 1 warning(s)' of an IssueLog, only the non-zero parts ('' when there is none)."""
    parts = [(len(log.errors), "error(s)"), (len(log.warnings), "warning(s)")]
    return ", ".join(f"{count} {label}" for count, label in parts if count)


def create_output_dir(output_dir, logger):
    """Create the run folder; False (error logged) when it cannot be created."""
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        logger.error(f"Output folder cannot be created: {output_dir} ({error.strerror or error}). Check that the "
                     "drive is available and that you may write there, or give another output folder in the "
                     "command.")
        return False
    return True


CALIBRATION = "calibration"
DECISION_HELPER = "decision-helper"
MODES = (CALIBRATION, DECISION_HELPER)


def run(inputs_dir, outputs_dir=None, workers=None, mode=CALIBRATION, run_dir=None):
    """Run the model on every peril of inputs_dir. Return a process exit code: 0 success,
    1 errors in the inputs or the outputs (reported), 2 unexpected error (details in run.log).

    outputs_dir: output folder given in the command; the run writes a new folder
    <run name>_<date> in it (<run name>_decision_helper_<date> for the decision helper).
    run_dir: exact run folder instead (tests); one of outputs_dir and run_dir is needed.
    workers: number of perils simulated at once (default: from the processors and the memory); the
    results do not depend on it.
    mode: CALIBRATION (calibration, simulation, catfiles, reports) or DECISION_HELPER (which severity
    law for each scenario LoB: calibration only, multiline.decision)."""
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}: {', '.join(MODES)}")
    if outputs_dir is None and run_dir is None:
        raise ValueError("an output folder is needed (outputs_dir or run_dir)")
    try:
        if mode == DECISION_HELPER:
            from multiline.decision.run import run_decision_helper   # imports this module
            return run_decision_helper(Path(inputs_dir), outputs_dir, run_dir)
        return _run(Path(inputs_dir), outputs_dir, run_dir, workers)
    except KeyboardInterrupt:
        get_logger().error("Run interrupted by the user.")
        return UNEXPECTED_ERROR_EXIT_CODE
    except Exception:  # noqa: BLE001 - last safety net: a clear message instead of a raw traceback
        logger = get_logger()
        logger.debug("Unexpected error", exc_info=True)
        logger.error("Unexpected error: the run stopped. Please send run.log (output folder) to the model "
                     "owner; the details of the error are at its end (if no run.log was written, send the "
                     "messages above).")
        return UNEXPECTED_ERROR_EXIT_CODE
    finally:
        close_logging()


def _run(inputs_dir, outputs_dir, run_dir, workers=None):
    logger = setup_logging()
    if not inputs_dir.is_dir():
        logger.error(f"Input folder not found: {inputs_dir}")
        return 1

    # --- 1. Run settings first: they give the run name, hence the run folder (and run.log)
    run_log = IssueLog()
    workbook = read_parameters(inputs_dir, run_log)
    settings = read_run_settings(inputs_dir, run_log, workbook) if workbook else None
    output_dir = run_folder(outputs_dir, run_dir, settings)
    if not create_output_dir(output_dir, logger):
        return 1
    logger = setup_logging(output_dir / RUN_LOG_FILE)
    logger.info(f"Multiline model v{__version__} - calibration run")
    logger.info(f"Inputs : {inputs_dir}")
    logger.info(f"Outputs: {output_dir}")
    if settings is None:
        log_issues(logger, "parameters", run_log)
        logger.error("Run stopped: fix parameters.xlsx first (see above).")
        return 1
    logger.info(f"Run settings ({settings.source}): {settings.simulated_years:,} simulated years, "
                f"{settings.catfile_years:,} catfile years, seed {SIMULATION_SEED} (fixed)")

    # --- 2. Peril folders (a previous year folder inside the input folder is not read as N perils),
    #        copy of the inputs into the run folder
    peril_dirs = find_peril_dirs(inputs_dir)
    nested = nested_previous_year(inputs_dir, settings)
    if nested is not None:
        peril_dirs = [folder for folder in peril_dirs if nested not in Path(folder).resolve().parents
                      and Path(folder).resolve() != nested]
        logger.info(f"Previous year folder inside the input folder: its perils are not perils of N ({nested})")
    if not peril_dirs:
        log_issues(logger, "parameters", run_log)
        logger.error(f"No peril folder found in {inputs_dir} (a peril folder holds {MISS_FACTORS_FILE})")
        return 1
    check_path_lengths(snapshot_paths(inputs_dir, output_dir), run_log, "inputs snapshot")
    try:
        snapshot_inputs(inputs_dir, output_dir)
    except (OSError, shutil.Error) as error:
        run_log.warning("RUN-SNAPSHOT", f"the copy of the inputs is incomplete: {error}", SNAPSHOT_DIR,
                        hint="close the input files open in another program; the run goes on")

    # --- 3. Read and check every peril, then the previous year (year-on-year analysis)
    logger.info(f"Reading and checking {len(peril_dirs)} peril folder(s)")
    perils = load_perils(inputs_dir, peril_dirs, settings, workbook, run_log)
    for name, (peril, log) in perils.items():
        if peril is not None:
            check_path_lengths(peril_output_paths(output_dir, name, peril), log, "output")
    check_path_lengths([table_path(output_dir, CURVES_TABLE)], run_log, "output")
    log_issues(logger, "parameters", run_log)
    for name, (peril, log) in perils.items():
        status = peril_status(peril, log)
        detail = f"{len(peril.lobs)} LoB(s)" if peril else "skipped"
        logger.info(f"- {name}: {status} ({', '.join(filter(None, [detail, counts(log)]))})")
        log_issues(logger, name, log)
    previous_year = read_previous_year(settings, perils, inputs_dir, logger)

    # --- 4. Calibrate the perils without input error (frequency, severity of every LoB)
    calibrations = {}
    checked = [name for name, (peril, log) in perils.items() if peril_status(peril, log) != "ERROR"]
    if checked:
        logger.info("")
        logger.info(f"Calibrating {len(checked)} peril(s)")
    for name in checked:
        peril, log = perils[name]
        calibration_log = IssueLog()
        calibrations[name] = calibrate_peril(peril, calibration_log)
        frequency = calibrations[name].frequency
        logger.info(f"- {name}: {frequency.distribution} frequency (mean {frequency.mean:g}, "
                    f"variance {frequency.variance:g})")
        for lob in calibrations[name].lobs.values():     # law and parameters of each LoB: run.log only
            logger.debug(f"    {describe_lob(lob)}")
        log_issues(logger, name, calibration_log)
        log.extend(calibration_log)

    # --- 5. Simulate, downsize and write each calibrated peril (in parallel), with its year-on-year steps
    details = {}
    ready = [name for name in checked if peril_status(*perils[name]) != "ERROR"]
    if ready:
        logger.info("")
        logger.info(f"Simulating {settings.simulated_years:,} years and downsizing to {settings.catfile_years:,} "
                    f"catfile years for {len(ready)} peril(s)")
    if ready:
        details.update(simulate_perils(ready, perils, calibrations, settings, output_dir, logger, workers,
                                       previous_year.perils if previous_year else None))
    if previous_year is not None:
        for name, matched in previous_year.perils.items():
            if "yoy_log" in details.get(name, {}):
                previous_year.logs[name].extend(details[name]["yoy_log"])
            else:
                previous_year.logs[name].error("YOY-STEPS", "no year-on-year analysis: the peril of N could not be "
                                               "simulated or written (see its errors)")
    # --- 6. Tables of details/, input_checks.csv, summary.xlsx, reports
    write_tables(output_dir, perils, details, run_log, logger)
    write_issues(output_dir / CHECKS_FILE, run_log, perils, previous_year)
    try:
        write_summary(output_dir / SUMMARY_FILE, run_log, perils, details, previous_year,
                      yoy_summary_rows(perils, details, previous_year) if previous_year is not None else None)
    except OSError as error:
        logger.error(f"summary.xlsx could not be written: {error}")
    report_written = write_reports(output_dir, settings, inputs_dir, run_log, perils, calibrations, details, logger,
                                   previous_year, workbook)

    # --- 7. End of the run: status of each peril, where the outputs are, the errors to look at
    valid = [name for name, (peril, log) in perils.items() if peril_status(peril, log) != "ERROR"]
    failed = [name for name in perils if name not in valid]
    logger.info("")
    logger.info("Summary")
    for name, (peril, log) in perils.items():
        logger.info(f"  {name:<30} {peril_status(peril, log)}")
    if report_written:
        logger.info(f"Run report: {output_dir / REPORT_FILE}")
        if (output_dir / ENTITY_REPORTS_DIR).is_dir():
            logger.info(f"Reports by entity: {output_dir / ENTITY_REPORTS_DIR}")
    logger.info(f"Run summary: {output_dir / SUMMARY_FILE}")
    if (output_dir / CATFILES_DIR).is_dir():
        logger.info(f"Catfiles: {output_dir / CATFILES_DIR}")
    logger.info(f"Errors and warnings: {output_dir / CHECKS_FILE}")
    if failed:
        logger.error(f"{len(failed)} peril(s) with errors were skipped: {', '.join(failed)}")
    if run_log.has_errors:
        logger.error(f"{len(run_log.errors)} error(s) of the run (parameters.xlsx, outputs): see above or in "
                     f"{CHECKS_FILE}")
    yoy_failed = previous_year is not None and previous_year.has_errors
    if yoy_failed:
        failures = yoy_failures(previous_year)
        logger.error(f"Year-on-year analysis: {len(failures)} problem(s), the results of N are "
                     f"not affected (details in {CHECKS_FILE}):")
        for where, issue in failures:
            logger.error(f"- {where}: [{issue.code}] {issue.message}" + (f" -> {issue.hint}" if issue.hint else ""))
    return 1 if failed or run_log.has_errors or yoy_failed else 0
