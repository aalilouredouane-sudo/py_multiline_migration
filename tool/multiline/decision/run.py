"""Decision helper run: read and check the inputs, fit every law on every scenario LoB, write the outputs.

No simulation: a few seconds for a whole input folder. Same input folder as the model run, with
Distributions_LoB.csv optional (when present, its laws are shown as the current choice). The output
folder is <output folder>/<run name>_decision_helper_<date> (output folder of the Run sheet of
parameters.xlsx, by default "outputs" next to the input folder). The year-on-year settings are ignored.
"""

from datetime import datetime
from pathlib import Path

from multiline import __version__
from multiline.common.issues import IssueLog
from multiline.common.layout import (CHECKS_FILE, DECISION_EXCEL_FILE, DECISION_REPORT_FILE, DECISION_RUN_SUFFIX,
                                     DETAILS_DIR, PROPOSED_INPUTS_DIR, RUN_LOG_FILE)
from multiline.common.logs import log_issues, setup_logging
from multiline.decision.analysis import DEFAULT_LAW, advise_peril
from multiline.decision.outputs import (build_content, write_page, write_proposed_inputs, write_tables,
                                        write_workbook)
from multiline.inputs.checks import peril_status
from multiline.inputs.reading import MISS_FACTORS_FILE, find_peril_dirs, load_perils, read_parameters, read_run_settings
from multiline.run.orchestration import write_issues


FLAG_PREFIX = "DH-"     # codes of the flags of the decision helper (multiline.decision.analysis)


def decision_output_dir(inputs_dir, settings, now):
    base = settings.output_dir if settings and settings.output_dir else Path(inputs_dir).parent / "outputs"
    run_name = settings.run_name if settings else "run"
    return base / f"{run_name}_{DECISION_RUN_SUFFIX}_{now:%Y%m%d_%H%M%S}"


def run_decision_helper(inputs_dir, output_dir=None):
    """Decision helper on every peril of inputs_dir. Exit code: 0 done, 1 a peril or the run has errors.
    Called by multiline.run.orchestration.run (mode DECISION_HELPER), which handles the unexpected errors."""
    started = datetime.now()
    logger = setup_logging()
    inputs_dir = Path(inputs_dir)
    if not inputs_dir.is_dir():
        logger.error(f"Input folder not found: {inputs_dir}")
        return 1
    run_log = IssueLog()
    workbook = read_parameters(inputs_dir, run_log)
    settings = read_run_settings(inputs_dir, run_log, workbook) if workbook else None
    output_dir = Path(output_dir) if output_dir else decision_output_dir(inputs_dir, settings, started)
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        logger.error(f"Output folder cannot be created: {output_dir} ({error.strerror or error}).")
        return 1
    logger = setup_logging(output_dir / RUN_LOG_FILE)
    logger.info(f"Multiline model v{__version__} - decision helper (severity laws, no simulation)")
    logger.info(f"Inputs : {inputs_dir}")
    logger.info(f"Outputs: {output_dir}")
    if settings is None:
        log_issues(logger, "parameters", run_log)
        logger.error("Stopped: fix parameters.xlsx first (see above).")
        return 1
    peril_dirs = find_peril_dirs(inputs_dir)
    if not peril_dirs:
        log_issues(logger, "parameters", run_log)
        logger.error(f"No peril folder found in {inputs_dir} (a peril folder holds {MISS_FACTORS_FILE})")
        return 1

    logger.info(f"Reading and checking {len(peril_dirs)} peril folder(s)")
    perils = load_perils(inputs_dir, peril_dirs, settings, workbook, run_log, default_law=DEFAULT_LAW)
    log_issues(logger, "parameters", run_log)
    advices = {}
    for name, (peril, log) in perils.items():
        if peril is not None and peril_status(peril, log) != "ERROR":
            advices[name] = advise_peril(peril, log)
        lobs = advices[name].lobs.values() if name in advices else []
        proposed = sum(1 for lob in lobs if lob.proposed_law is not None)
        flagged = sum(1 for lob in lobs if lob.flags)
        detail = f"{proposed} law(s) proposed, {flagged} LoB(s) flagged" if name in advices else "skipped"
        logger.info(f"- {name}: {peril_status(peril, log)} ({detail})")
        flags = IssueLog([issue for issue in log.issues if issue.code.startswith(FLAG_PREFIX)])
        log_issues(logger, name, IssueLog([issue for issue in log.issues if not issue.code.startswith(FLAG_PREFIX)]))
        for issue in flags.issues:      # in run.log only: they are in the page, the workbook and input_checks.csv
            logger.debug(f"  {name}: {issue.describe()}")

    content = build_content(settings, inputs_dir, output_dir, run_log, perils, advices, started)
    write_page(output_dir / DECISION_REPORT_FILE, content)
    write_workbook(output_dir / DECISION_EXCEL_FILE, content)
    write_tables(output_dir, content)
    write_proposed_inputs(output_dir, inputs_dir, perils, advices)
    write_issues(output_dir / CHECKS_FILE, run_log, perils)

    failed = [name for name in perils if name not in advices]
    logger.info("")
    logger.info(f"Decision helper: {output_dir / DECISION_REPORT_FILE}")
    logger.info(f"Workbook: {output_dir / DECISION_EXCEL_FILE} (tables also in {DETAILS_DIR}/)")
    logger.info(f"Proposed laws: {output_dir / PROPOSED_INPUTS_DIR}")
    logger.info(f"Errors, warnings and flags: {output_dir / CHECKS_FILE}")
    if failed:
        logger.error(f"{len(failed)} peril(s) with errors were skipped: {', '.join(failed)}")
    return 1 if failed or run_log.has_errors else 0
