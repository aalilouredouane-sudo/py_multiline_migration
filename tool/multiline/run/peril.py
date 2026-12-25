"""Run of one checked and calibrated peril: simulation, scenario backtest, downsizing to the
catfile, its files and, with a previous year, the year-on-year steps. The rows of its tables of
details/ are returned (written for the whole run by multiline.run.orchestration)."""

from pathlib import Path

from multiline.common.issues import IssueLog
from multiline.common.logs import log_issues
from multiline.downsizing.catfile import CatfileError, build_catfile
from multiline.inputs.checks import catfile_name as checks_catfile_name
from multiline.reporting.tables import write_peril_outputs
from multiline.reporting.yoy_tables import display_text, yoy_tables
from multiline.simulation.backtest import check_backtest, describe_backtest, scenario_backtest
from multiline.simulation.losses import TOTAL, simulate_peril
from multiline.yoy.steps import YoyError, run_yoy


def simulate_and_write(name, peril, calibration, settings, output_dir, log, logger, previous=None):
    """Simulate a calibrated peril, backtest it, downsize it and write its files; then, when
    previous (PreviousYearPeril) is given, run its year-on-year steps.

    Returns the figures of the run summary and, in details["tables"], the rows of its tables of
    details/; problems go to log (the peril is then in error); the year-on-year results and
    problems go to details["yoy"] and details["yoy_log"], never to log.
    """
    result = simulate_peril(peril, calibration, settings.simulated_years)
    logger.debug(f"- {name}: {result.events:,} events in {result.seconds:.1f} s "
                 f"(copula factor: {result.copula_method})")
    details = {"frequency": calibration.frequency, "events": result.events}
    backtest = scenario_backtest(peril, calibration, result)
    for row in backtest:        # simulated against scenario losses, LoB by LoB: run.log only
        logger.debug(f"    {row.lob}: {describe_backtest(row)}")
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
    try:
        figures, tables = write_peril_outputs(output_dir, name, peril, calibration, result, backtest, catfile,
                                              settings)
    except OSError as error:
        log.error("OUT-WRITE", f"outputs not written: {error}", str(output_dir), hint="close the files open in "
                  "another program and check the free disk space")
        return details
    details["figures"] = figures
    details["tables"] = tables
    details["backtest"] = backtest
    details["stec"] = figures.catfile_stec
    details["full_stec"] = figures.full_stec
    details["catfile"] = checks_catfile_name(parameters)
    mean, aep_200, stec_value = details["stec"][TOTAL]
    # The line of the peril in the console: its STEC (catfile); the catfile detail goes to run.log
    logger.info(f"- {name}: STEC {stec_value:,.0f} (AEP 200 {aep_200:,.0f} - mean {mean:,.0f})")
    logger.debug(f"    catfile: {catfile.events:,} events in {catfile.years:,} years, event IDs "
                 f"{parameters.first_event_id:,} to {parameters.first_event_id + max(catfile.events, 1) - 1:,}")
    if previous is not None:
        del result      # memory: only the N catfile is needed (step 9)
        details["yoy"], details["yoy_log"] = year_on_year(name, previous, peril, settings, catfile, logger)
        if details["yoy"] is not None:
            tables.update(yoy_tables(details["yoy"]))
    return details


def year_on_year(name, previous, peril, settings, catfile, logger):
    """Year-on-year steps of one peril, after its N run: (YoyResult or None, IssueLog)."""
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
        # Console: the move of the STEC from the previous year to N; the table of the steps goes to run.log
        first, last = yoy.steps[0].value(TOTAL, "stec"), yoy.steps[-1].value(TOTAL, "stec")
        logger.info(f"    year-on-year: STEC previous year {first:,.0f} -> N {last:,.0f} ({last - first:+,.0f})")
        logger.debug(f"    year-on-year (previous year {previous.name}): {len(computed)} step(s) computed "
                     f"({', '.join(computed)}) in {yoy.seconds:.1f} s; total STEC:")
        before = None
        for step in yoy.steps:
            value = step.value(TOTAL, "stec")
            effect = "" if before is None else f" ({value - before:+,.0f})"
            what = "; ".join(describe_change(change) for change in step.changes[:3])
            if len(step.changes) > 3:
                what += f"; +{len(step.changes) - 3} more"
            line = f"      {step.step.id:<3}{step.step.name:<16}{value:>18,.0f}{effect}"
            logger.debug(line + (f"  {what}" if what else ""))
            before = value
    log_issues(logger, f"{name}: year-on-year", yoy_log)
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
    note = f" ({change.note})" if change.note else ""
    return f"{where}{change.item} {display_text(change.previous)} -> {display_text(change.current)}{note}"
