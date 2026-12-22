"""Run orchestration: read and check the inputs of every peril, calibrate and simulate them.

A peril with an input error, or whose chosen severity law cannot be fitted, is reported
and skipped; the other perils go on. Downsizing and outputs are plugged in by the next
migration phases.
"""

import csv
import shutil
from datetime import datetime
from pathlib import Path

from multiline import __version__
from multiline.calibration import calibrate_peril, describe_lob
from multiline.checks import peril_status
from multiline.inputs import LEGACY_USER_CHOICE, MISS_FACTORS_FILE, load_perils, read_parameters, read_run_settings
from multiline.issues import IssueLog
from multiline.model import SIMULATION_SEED
from multiline.simulation import check_backtest, describe_backtest, scenario_backtest, simulate_peril
from multiline.logs import close_logging, get_logger, setup_logging

SNAPSHOT_DIR = "inputs_snapshot"
CHECKS_FILE = "input_checks.csv"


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


def snapshot_inputs(inputs_dir, output_dir):
    """Copy the input folder into the outputs (traceability, future year-on-year analysis)."""
    output_dir = output_dir.resolve()

    def ignore(folder, names):
        return [name for name in names if (Path(folder) / name).resolve() == output_dir or name.startswith("~$")]

    shutil.copytree(inputs_dir, output_dir / SNAPSHOT_DIR, ignore=ignore)


def write_issues(path, run_log, perils):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["peril", "severity", "code", "file", "location", "message", "hint"])
        for issue in run_log.issues:
            writer.writerow(["(run)", issue.severity, issue.code, issue.file, issue.location, issue.message, issue.hint])
        for name, (_, log) in perils.items():
            for issue in log.issues:
                writer.writerow([name, issue.severity, issue.code, issue.file, issue.location, issue.message, issue.hint])


def log_issues(logger, title, log):
    for issue in log.errors:
        logger.error(f"  {title}: {issue.describe()}")
    for issue in log.warnings:
        logger.warning(f"  {title}: {issue.describe()}")


def run(inputs_dir, output_dir=None):
    """Run the model on every peril of inputs_dir. Return a process exit code (0 = success)."""
    try:
        return _run(Path(inputs_dir), output_dir)
    finally:
        close_logging()


def _run(inputs_dir, output_dir):
    logger = setup_logging()
    if not inputs_dir.is_dir():
        logger.error(f"Input folder not found: {inputs_dir}")
        return 1

    # Run settings first: they decide where the outputs (and run.log) go.
    run_log = IssueLog()
    workbook = read_parameters(inputs_dir, run_log)
    settings = read_run_settings(inputs_dir, run_log, workbook) if workbook else None
    output_dir = Path(output_dir) if output_dir else resolve_output_dir(inputs_dir, settings)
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
    if not peril_dirs:
        log_issues(logger, "parameters", run_log)
        logger.error(f"No peril folder found in {inputs_dir} (a peril folder holds {MISS_FACTORS_FILE})")
        return 1
    snapshot_inputs(inputs_dir, output_dir)

    logger.info(f"Reading and checking {len(peril_dirs)} peril folder(s)")
    perils = load_perils(inputs_dir, peril_dirs, settings, workbook, run_log)
    log_issues(logger, "parameters", run_log)
    for name, (peril, log) in perils.items():
        status = peril_status(peril, log)
        detail = f"{len(peril.lobs)} LoB(s), {peril.input_format} format" if peril else "skipped"
        logger.info(f"- {name}: {status} ({detail}, {len(log.errors)} error(s), {len(log.warnings)} warning(s))")
        log_issues(logger, name, log)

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

    simulations = {}
    ready = [name for name in checked if peril_status(*perils[name]) != "ERROR"]
    if ready:
        logger.info("")
        logger.info(f"Simulating {settings.simulated_years:,} years for {len(ready)} peril(s)")
    for name in ready:
        peril, log = perils[name]
        simulations[name] = simulate_peril(peril, calibrations[name], settings.simulated_years)
        result = simulations[name]
        logger.info(f"- {name}: {result.events:,} events in {result.seconds:.1f} s "
                    f"(copula factor: {result.copula_method})")
        backtest = scenario_backtest(peril, calibrations[name], result)
        for row in backtest:
            logger.info(f"    {row.lob}: {describe_backtest(row)}")
        simulation_log = IssueLog()
        check_backtest(backtest, result.years, simulation_log)
        log_issues(logger, name, simulation_log)
        log.extend(simulation_log)
    write_issues(output_dir / CHECKS_FILE, run_log, perils)

    valid = [name for name, (peril, log) in perils.items() if peril_status(peril, log) != "ERROR"]
    failed = [name for name in perils if name not in valid]
    logger.info("")
    logger.info("Summary")
    for name, (peril, log) in perils.items():
        logger.info(f"  {name:<30} {peril_status(peril, log)}")
    logger.info(f"Input checks written to {output_dir / CHECKS_FILE}")
    if failed:
        logger.error(f"{len(failed)} peril(s) with errors were skipped: {', '.join(failed)}")
    if run_log.has_errors:
        logger.error(f"{len(run_log.errors)} error(s) in parameters.xlsx: see above or in {CHECKS_FILE}")
    logger.warning("Downsizing and outputs are not implemented yet (migration phase 4).")
    return 1 if failed or run_log.has_errors else 0
