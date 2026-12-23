"""Run orchestration: read and check the inputs of every peril, calibrate, simulate and
downsize them, and write the outputs.

A peril with an input error, whose chosen severity law cannot be fitted, or whose catfile
cannot be written, is reported and skipped; the other perils go on. The perils are
simulated one at a time and their simulation is released once its outputs are written.
"""

import csv
import logging
import multiprocessing
import os
import shutil
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from datetime import datetime
from pathlib import Path

from multiline import __version__
from multiline.calibration import calibrate_peril, describe_lob
from multiline.checks import catfile_name as checks_catfile_name, peril_status
from multiline.inputs import (LEGACY_USER_CHOICE, MISS_FACTORS_FILE, load_perils, read_parameters, read_run_settings,
                              folder_key, safe_folder_name)
from multiline.issues import IssueLog
from multiline.model import SIMULATION_SEED
from multiline.downsizing import CatfileError, build_catfile
from multiline.outputs import (BACKTESTS_DIR, CALIBRATION_DIR, CATFILE_DIR, PLOTS_DIR, SNAPSHOT_DIR, SUMMARY_FILE,
                               full_size_catfile_name, severity_table_name, write_peril_outputs, write_summary)
from multiline.report import build_peril_report, build_run_report, peril_yoy_report
from multiline.report_excel import write_excel_report
from multiline.report_html import write_html_report
from multiline.simulation import TOTAL, check_backtest, describe_backtest, scenario_backtest, simulate_peril
from multiline.logs import close_logging, get_logger, setup_logging
from multiline.yoy import YoyError, run_yoy
from multiline.yoy_inputs import PREVIOUS_YEAR, load_previous_year
from multiline.yoy_outputs import YOY_DIR, write_yoy

CHECKS_FILE = "input_checks.csv"
REPORT_FILE = "report.html"
ENTITY_REPORTS_DIR = "reports"           # one report.html per entity (runs of several entities)
EXCEL_REPORT_FILE = "result_report.xlsx"
WINDOWS_MAX_PATH = 259     # longest file path Windows accepts by default (260 with the terminating null)


def find_peril_dirs(inputs_dir):
    """Return the peril folders found anywhere under inputs_dir, sorted by path.

    A peril folder holds Multiline_miss_factors.csv (or, legacy format, the file
    user_choice/user_choice_parameters.xlsx).
    """
    inputs_dir = Path(inputs_dir)
    markers = [*inputs_dir.rglob(MISS_FACTORS_FILE), *inputs_dir.rglob(LEGACY_USER_CHOICE.name)]
    peril_dirs = set()
    for marker in markers:
        if SNAPSHOT_DIR in marker.relative_to(inputs_dir).parts:
            continue
        if marker.name == MISS_FACTORS_FILE:
            peril_dirs.add(marker.parent)
        elif marker.parent.name == LEGACY_USER_CHOICE.parent.name:
            peril_dirs.add(marker.parent.parent)
    return sorted(peril_dirs)


def resolve_output_dir(inputs_dir, settings, now=None):
    """<output folder>/<run name>_<timestamp>; output folder defaults to "outputs" next to the inputs."""
    now = now or datetime.now()
    base = settings.output_dir if settings and settings.output_dir else Path(inputs_dir).parent / "outputs"
    run_name = settings.run_name if settings else "run"
    return base / f"{run_name}_{now:%Y%m%d_%H%M%S}"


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
    """Longest paths among the files written for a peril (catfiles, LoB files, plots, report)."""
    folder = Path(output_dir) / name
    parameters = peril.parameters
    paths = [folder / CATFILE_DIR / full_size_catfile_name(parameters),
             folder / CATFILE_DIR / checks_catfile_name(parameters),
             folder / BACKTESTS_DIR / "aep_oep_full_size.csv", folder / EXCEL_REPORT_FILE]
    for lob in peril.lobs:
        paths += [folder / CALIBRATION_DIR / severity_table_name(lob), folder / PLOTS_DIR / f"aep_oep_{lob}.png"]
    return paths


def check_path_lengths(paths, log, what):
    """Warning RUN-PATH-LENGTH when a path is longer than Windows accepts by default."""
    long_paths = sorted((str(path) for path in paths if len(str(path)) > WINDOWS_MAX_PATH), key=len)
    if long_paths:
        log.warning("RUN-PATH-LENGTH", f"{len(long_paths)} {what} path(s) longer than {WINDOWS_MAX_PATH} "
                    f"characters (longest: {len(long_paths[-1])}, {long_paths[-1]})", what,
                    hint="Windows may refuse to write them: choose a shorter output folder in the Run sheet "
                         "of parameters.xlsx, or shorter folder names")
    return bool(long_paths)


def snapshot_inputs(inputs_dir, output_dir):
    """Copy the input folder into the outputs (traceability, future year-on-year analysis)."""
    excluded = excluded_from_snapshot(inputs_dir, output_dir)
    output_dir = output_dir.resolve()

    def ignore(folder, names):
        return [name for name in names if (Path(folder) / name).resolve() in excluded or name.startswith("~$")]

    shutil.copytree(inputs_dir, output_dir / SNAPSHOT_DIR, ignore=ignore)


def write_issues(path, run_log, perils, previous_year=None):
    """input_checks.csv: run issues, peril issues, then the year-on-year issues (previous_year:
    PreviousYearInputs or None): of the run, of each N peril, of each previous year peril."""
    rows = [("(run)", run_log)] + [(name, log) for name, (_, log) in perils.items()]
    if previous_year is not None:
        rows.append(("(run)", previous_year.run_log))
        rows += list(previous_year.logs.items())
        rows += [(f"{PREVIOUS_YEAR}/{name}", log) for name, (_, log) in previous_year.previous.items()]
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["peril", "severity", "code", "file", "location", "message", "hint"])
        for name, log in rows:
            for issue in log.issues:
                writer.writerow([name, issue.severity, issue.code, issue.file, issue.location, issue.message, issue.hint])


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
        logger.info(f"- {PREVIOUS_YEAR}/{name}: {status} ({len(log.errors)} error(s), {len(log.warnings)} warning(s))")
        for issue in log.errors:
            logger.error(f"  {PREVIOUS_YEAR}/{name}: {issue.describe()}")
    for name, log in previous_year.logs.items():
        matched = previous_year.perils.get(name)
        if matched is not None:
            detail = f"previous year peril {matched.name}"
            if matched.renamed:
                detail += f", {len(matched.renamed)} renamed LoB(s)"
            if matched.unit_factor != 1:
                detail += f", amounts x {matched.unit_factor:g} (unit of N)"
            logger.info(f"- {name}: {detail}")
        else:
            logger.info(f"- {name}: no year-on-year analysis")
        log_issues(logger, name, log)
    return previous_year


def log_issues(logger, title, log):
    for issue in log.errors:
        logger.error(f"  {title}: {issue.describe()}")
    for issue in log.warnings:
        logger.warning(f"  {title}: {issue.describe()}")


def simulate_and_write(name, peril, calibration, settings, output_dir, log, logger, previous=None):
    """Simulate a calibrated peril, backtest it, downsize it and write its outputs; then, when
    previous (PreviousYearPeril) is given, run its year-on-year steps.

    Returns the figures of the run summary; problems go to log (the peril is then in error); the
    year-on-year results and problems go to details["yoy"] and details["yoy_log"], never to log.
    """
    result = simulate_peril(peril, calibration, settings.simulated_years)
    logger.info(f"- {name}: {result.events:,} events in {result.seconds:.1f} s "
                f"(copula factor: {result.copula_method})")
    details = {"frequency": calibration.frequency, "events": result.events}
    backtest = scenario_backtest(peril, calibration, result)
    for row in backtest:
        logger.info(f"    {row.lob}: {describe_backtest(row)}")
    check_backtest(backtest, result.years, log)

    parameters = peril.parameters
    try:
        catfile = build_catfile(result, settings.catfile_years, parameters.first_event_id, parameters.last_event_id,
                                peril.catfile_lob_names)
    except CatfileError as error:
        log.error("OUT-CATFILE", f"catfile not written: {error}", "peril parameters",
                  hint="increase the last event ID, or check the simulated and catfile years")
        return details
    details["catfile_events"] = catfile.events
    folder = output_dir / name
    try:
        figures = write_peril_outputs(folder, peril, calibration, result, backtest, catfile, settings)
    except OSError as error:
        log.error("OUT-WRITE", f"outputs not written: {error}", str(folder), hint="close the files open in another "
                  "program and check the free disk space")
        return details
    details["figures"] = figures
    details["backtest"] = backtest
    details["stec"] = figures.catfile_stec
    details["full_stec"] = figures.full_stec
    details["catfile"] = checks_catfile_name(parameters)
    mean, aep_200, stec_value = details["stec"][TOTAL]
    logger.info(f"    catfile: {catfile.events:,} events in {catfile.years:,} years, event IDs "
                f"{parameters.first_event_id:,} to {parameters.first_event_id + max(catfile.events, 1) - 1:,}; "
                f"STEC {stec_value:,.0f} (AEP 200 {aep_200:,.0f} - mean {mean:,.0f})")
    logger.info(f"    outputs: {folder}")
    if previous is not None:
        del result      # memory: only the N catfile is needed (step 9)
        details["yoy"], details["yoy_log"] = year_on_year(name, previous, peril, settings, catfile, logger, folder)
    return details


def year_on_year(name, previous, peril, settings, catfile, logger, folder=None):
    """Year-on-year steps of one peril, after its N run: (YoyResult or None, IssueLog). The step
    tables are written to folder/yoy (folder: output folder of the peril)."""
    yoy_log = IssueLog()
    try:
        yoy = run_yoy(previous, peril, (previous.simulated_years, previous.catfile_years),
                      (settings.simulated_years, settings.catfile_years), catfile, yoy_log)
    except YoyError as error:
        yoy_log.error("YOY-STEPS", f"no year-on-year analysis: {error}")
        yoy = None
    except Exception as error:  # noqa: BLE001 - the year-on-year analysis never stops the N run
        logger.debug("Unexpected error in the year-on-year analysis", exc_info=True)
        yoy_log.error("YOY-STEPS", f"no year-on-year analysis: unexpected error ({type(error).__name__}: {error})",
                      hint="please send run.log to the model owner")
        yoy = None
    if yoy is not None:
        computed = [step.step.id for step in yoy.steps if step.computed]
        logger.info(f"    year-on-year (previous year {previous.name}): {len(computed)} step(s) computed "
                    f"({', '.join(computed)}) in {yoy.seconds:.1f} s; total STEC:")
        before = None
        for step in yoy.steps:
            value = step.value(TOTAL, "stec")
            effect = "" if before is None else f" ({value - before:+,.0f})"
            what = "; ".join(describe_change(change) for change in step.changes[:3])
            if len(step.changes) > 3:
                what += f"; +{len(step.changes) - 3} more"
            logger.info(f"      {step.step.id:<3}{step.step.name:<16}{value:>18,.0f}{effect}" + (f"  {what}" if what else ""))
            before = value
        if folder is not None:
            try:
                logger.info(f"    year-on-year outputs: {write_yoy(folder, yoy)}")
            except OSError as error:
                yoy_log.error("YOY-WRITE", f"year-on-year tables not written: {error}", str(folder / YOY_DIR),
                              hint="close the files open in another program and check the free disk space")
    for issue in yoy_log.errors:
        logger.error(f"  {name}: year-on-year: {issue.describe()}")
    for issue in yoy_log.warnings:
        logger.warning(f"  {name}: year-on-year: {issue.describe()}")
    return yoy, yoy_log


def describe_change(change):
    """Short text of a Change for the run log."""
    where = f"{change.lob} " if change.lob else ""
    if change.note.startswith("deferred to"):
        return f"{where}{change.item} {change.note}"
    if change.item in ("LoB removed", "LoB added"):
        return f"{change.item}: {change.lob}"
    if change.item == "published figures":
        return f"catfile {Path(change.previous).name}"

    def text(value):
        if isinstance(value, float):
            return f"{value:,.0f}" if abs(value) >= 1000 else f"{value:g}"
        if isinstance(value, tuple):
            return "/".join(text(v) for v in value)
        return str(value)
    note = f" ({change.note})" if change.note else ""
    return f"{where}{change.item} {text(change.previous)} -> {text(change.current)}{note}"


# ------------------------------------------------------------------------------------ perils in parallel

BYTES_PER_VALUE = 8
YOY_MEMORY_FACTOR = 1.5      # peak memory of a peril with year-on-year analysis / without
MEMORY_SHARE = 0.5           # share of the physical memory the parallel perils may use together


class _RecordList(logging.Handler):
    """Keeps the log messages of a peril run in a worker process, to replay them in the run log."""

    def __init__(self):
        super().__init__(logging.DEBUG)
        self.records = []

    def emit(self, record):
        self.records.append((record.levelno, record.getMessage()))


def _peril_job(job):
    """Simulate and write one peril (in a worker process): (details, issues, log messages)."""
    name, peril, calibration, settings, output_dir, previous = job
    logger = logging.getLogger(f"multiline.worker.{os.getpid()}")
    logger.handlers.clear()
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    records = _RecordList()
    logger.addHandler(records)
    peril_log = IssueLog()
    details = simulate_and_write(name, peril, calibration, settings, output_dir, peril_log, logger, previous)
    return details, peril_log, records.records


def physical_memory():
    """Physical memory of the computer in bytes, or None if unknown."""
    try:
        if os.name == "nt":
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            status = MemoryStatus()
            status.dwLength = ctypes.sizeof(MemoryStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            return int(status.ullTotalPhys)
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (AttributeError, OSError, ValueError):
        return None


def peril_memory(peril, settings, yoy=False):
    """Rough peak memory of one peril run: event losses (a few copies) and annual AEP / OEP samples;
    x 1.5 with a year-on-year analysis (the simulation of the previous step is kept while a step is
    simulated: +50 % measured on the sample folder, 2026-12-23)."""
    columns = len(peril.lobs) + 1
    events = settings.simulated_years * max(peril.parameters.frequency_mean, 0.0)
    return (YOY_MEMORY_FACTOR if yoy else 1) * BYTES_PER_VALUE * (4 * events * columns
                                                                  + 6 * settings.simulated_years * columns)


def worker_count(names, perils, settings, memory=None, cpus=None, previous=None):
    """Number of perils simulated at once: one per processor (one processor left free), bounded by memory."""
    cpus = cpus if cpus is not None else (os.cpu_count() or 1)
    memory = memory if memory is not None else physical_memory()
    if len(names) < 2 or cpus < 2:
        return 1
    previous = previous or {}
    largest = max(peril_memory(perils[name][0], settings, name in previous) for name in names)
    by_memory = int(MEMORY_SHARE * memory // largest) if memory else 2
    return max(1, min(cpus - 1, len(names), by_memory))


def simulate_perils(names, perils, calibrations, settings, output_dir, logger, workers=None, previous=None):
    """simulate_and_write for every peril, several at once in worker processes.

    The log messages of each peril are replayed in the run log in the order of the perils, so that run.log
    is the same as with one peril at a time; the results do not depend on the number of workers (each
    peril has its own random numbers). If the worker processes fail (e.g. out of memory), the perils not
    done yet are simulated one at a time.
    """
    previous = previous or {}
    workers = workers if workers is not None else worker_count(names, perils, settings, previous=previous)
    results = {}
    if workers > 1:
        logger.info(f"  {workers} perils at a time ({os.cpu_count()} processors)")
        order = sorted(names, key=lambda name: -peril_memory(perils[name][0], settings, name in previous))
        try:
            with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn")) as pool:
                futures = {name: pool.submit(_peril_job, (name, perils[name][0], calibrations[name], settings,
                                                          output_dir, previous.get(name))) for name in order}
                for name in names:
                    results[name] = futures[name].result()
                    _replay(name, results[name], perils, logger)
        except BrokenProcessPool:
            logger.warning("  the parallel simulation stopped (not enough memory?): the remaining perils are "
                           "simulated one at a time")
    for name in names:
        if name not in results:
            results[name] = _peril_job((name, perils[name][0], calibrations[name], settings, output_dir,
                                        previous.get(name)))
            _replay(name, results[name], perils, logger)
    return {name: results[name][0] for name in names}


def _replay(name, result, perils, logger):
    _, peril_log, records = result
    for level, message in records:
        logger.log(level, message)
    log_issues(logger, name, peril_log)
    perils[name][1].extend(peril_log)


def write_reports(output_dir, settings, inputs_dir, run_log, perils, calibrations, details, logger,
                  previous_year=None, workbook=None):
    """result_report.xlsx of every downsized peril and report.html of the run. A report that
    cannot be written is logged as an error; it never stops the run. Return True if report.html
    was written. previous_year (PreviousYearInputs): adds the year-on-year results (YoY sheet and tab).
    workbook (ParametersWorkbook): gives the entity of a peril whose inputs could not be read."""
    reports = []
    for name, (peril, log) in perils.items():
        try:
            report = build_peril_report(name, peril, log, calibrations.get(name), details.get(name),
                                        settings.simulated_years)
            if previous_year is not None and name in previous_year.logs:
                report["yoy"] = peril_yoy_report(details.get(name, {}).get("yoy"), previous_year.logs[name])
        except Exception as error:  # noqa: BLE001 - a report problem must not stop the run
            logger.error(f"{name}: report content could not be built: {error!r}")
            report = {"name": name, "status": "ERROR", "issues": []}
        report["entity"] = peril_entity(name, peril, workbook)
        reports.append(report)
        if "key" in report:
            try:
                write_excel_report(output_dir / name / EXCEL_REPORT_FILE, report)
            except Exception as error:  # noqa: BLE001
                logger.error(f"{name}: {EXCEL_REPORT_FILE} could not be written: {error!r}")
    try:
        run_report = build_run_report(settings, inputs_dir, output_dir, run_log, reports, previous_year=previous_year)
        write_html_report(output_dir / REPORT_FILE, run_report)
    except Exception as error:  # noqa: BLE001
        logger.error(f"{REPORT_FILE} could not be written: {error!r}")
        return False
    write_entity_reports(output_dir, run_report, logger)
    return True


def peril_entity(name, peril, workbook):
    """Entity of a peril: from its inputs, else from its row of parameters.xlsx (inputs in error); None if unknown."""
    if peril is not None:
        return peril.parameters.entity
    row = workbook.peril_rows.get(folder_key(name)) if workbook is not None and workbook.found else None
    entity = row[1].get("entity") if row else None
    return str(entity).strip() or None if entity is not None else None


def entity_of(report):
    return report.get("entity") or (report.get("inputs") or {}).get("entity")


def write_entity_reports(output_dir, run_report, logger):
    """reports/<entity>.html: the run report restricted to the perils of one entity (with the run
    issues), when the run has perils of several entities; each entity gets a lighter file of its own.
    A peril whose entity is unknown (inputs not read) is in the run report only. Returns the paths."""
    entities = sorted({entity_of(report) for report in run_report["perils"]} - {None})
    if len(entities) < 2:
        return []
    paths = []
    for entity in entities:
        stem = safe_folder_name(entity, "entity")
        while (output_dir / ENTITY_REPORTS_DIR / f"{stem}.html") in paths:   # two names giving one file name
            stem += "_"
        path = output_dir / ENTITY_REPORTS_DIR / f"{stem}.html"
        try:
            write_html_report(path, {**run_report, "title": f"{run_report['title']} - {entity}", "entity": entity,
                                     "perils": [r for r in run_report["perils"] if entity_of(r) == entity]})
            paths.append(path)
        except Exception as error:  # noqa: BLE001 - a report problem must not stop the run
            logger.error(f"{ENTITY_REPORTS_DIR}/{path.name} could not be written: {error!r}")
    return paths


UNEXPECTED_ERROR_EXIT_CODE = 2


def run(inputs_dir, output_dir=None, workers=None):
    """Run the model on every peril of inputs_dir. Return a process exit code: 0 success,
    1 errors in the inputs or the outputs (reported), 2 unexpected error (details in run.log).

    workers: number of perils simulated at once (default: from the processors and the memory); the
    results do not depend on it."""
    try:
        return _run(Path(inputs_dir), output_dir, workers)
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


def _run(inputs_dir, output_dir, workers=None):
    logger = setup_logging()
    if not inputs_dir.is_dir():
        logger.error(f"Input folder not found: {inputs_dir}")
        return 1

    # Run settings first: they decide where the outputs (and run.log) go.
    run_log = IssueLog()
    workbook = read_parameters(inputs_dir, run_log)
    settings = read_run_settings(inputs_dir, run_log, workbook) if workbook else None
    output_dir = Path(output_dir) if output_dir else resolve_output_dir(inputs_dir, settings)
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        logger.error(f"Output folder cannot be created: {output_dir} ({error.strerror or error}). Check that the "
                     "drive is available and that you may write there, or choose another output folder in the "
                     "Run sheet of parameters.xlsx.")
        return 1
    logger = setup_logging(output_dir / "run.log")
    logger.info(f"Multiline model v{__version__}")
    logger.info(f"Inputs : {inputs_dir}")
    logger.info(f"Outputs: {output_dir}")
    if settings is None:
        log_issues(logger, "parameters", run_log)
        logger.error("Run stopped: fix the Run sheet of parameters.xlsx first.")
        return 1
    logger.info(f"Run settings ({settings.source}): {settings.simulated_years:,} simulated years, "
                f"{settings.catfile_years:,} catfile years, seed {SIMULATION_SEED} (fixed)")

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

    logger.info(f"Reading and checking {len(peril_dirs)} peril folder(s)")
    perils = load_perils(inputs_dir, peril_dirs, settings, workbook, run_log)
    for name, (peril, log) in perils.items():
        if peril is not None:
            check_path_lengths(peril_output_paths(output_dir, name, peril), log, "output")
    log_issues(logger, "parameters", run_log)
    for name, (peril, log) in perils.items():
        status = peril_status(peril, log)
        detail = f"{len(peril.lobs)} LoB(s), {peril.input_format} format" if peril else "skipped"
        logger.info(f"- {name}: {status} ({detail}, {len(log.errors)} error(s), {len(log.warnings)} warning(s))")
        log_issues(logger, name, log)
    previous_year = read_previous_year(settings, perils, inputs_dir, logger)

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
        for lob in calibrations[name].lobs.values():
            logger.info(f"    {describe_lob(lob)}")
        log_issues(logger, name, calibration_log)
        log.extend(calibration_log)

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
    write_issues(output_dir / CHECKS_FILE, run_log, perils, previous_year)
    try:
        write_summary(output_dir / SUMMARY_FILE, run_log, perils, details, previous_year)
    except OSError as error:
        logger.error(f"summary.xlsx could not be written: {error}")
    report_written = write_reports(output_dir, settings, inputs_dir, run_log, perils, calibrations, details, logger,
                                   previous_year, workbook)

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
    logger.info(f"Errors and warnings: {output_dir / CHECKS_FILE}")
    if failed:
        logger.error(f"{len(failed)} peril(s) with errors were skipped: {', '.join(failed)}")
    if run_log.has_errors:
        logger.error(f"{len(run_log.errors)} error(s) in parameters.xlsx: see above or in {CHECKS_FILE}")
    yoy_failed = previous_year is not None and previous_year.has_errors
    if yoy_failed:
        logger.error(f"Year-on-year analysis: {len(yoy_failures(previous_year))} problem(s), the results of N are "
                     f"not affected (details in {CHECKS_FILE}):")
        for where, issue in yoy_failures(previous_year):
            logger.error(f"  {where}: [{issue.code}] {issue.message}" + (f" -> {issue.hint}" if issue.hint else ""))
    return 1 if failed or run_log.has_errors or yoy_failed else 0
