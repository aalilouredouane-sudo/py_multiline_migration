"""Reports of the run: details/<peril>/result_report.xlsx of every downsized peril, report.html of the
run and, for a run of several entities, reports/<entity>.html."""

from multiline.common.layout import ENTITY_REPORTS_DIR, EXCEL_REPORT_FILE, REPORT_FILE, peril_details_dir
from multiline.inputs.reading import folder_key, safe_folder_name
from multiline.reporting.content import build_peril_report, build_run_report, peril_yoy_report
from multiline.reporting.excel import write_excel_report
from multiline.reporting.html import write_html_report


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
                write_excel_report(peril_details_dir(output_dir, name) / EXCEL_REPORT_FILE, report)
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


def write_entity_reports(output_dir, run_report, logger):
    """reports/<entity>.html: the run report restricted to the perils of one entity (with the run
    issues), when the run has perils of several entities; each entity gets a lighter file of its own.
    A peril whose entity is unknown (inputs not read) is in the run report only."""
    entities = sorted({report["entity"] for report in run_report["perils"]} - {None})
    if len(entities) < 2:
        return
    paths = []
    for entity in entities:
        stem = safe_folder_name(entity, "entity")
        while (output_dir / ENTITY_REPORTS_DIR / f"{stem}.html") in paths:   # two names giving one file name
            stem += "_"
        path = output_dir / ENTITY_REPORTS_DIR / f"{stem}.html"
        try:
            write_html_report(path, {**run_report, "title": f"{run_report['title']} - {entity}", "entity": entity,
                                     "perils": [r for r in run_report["perils"] if r["entity"] == entity]})
            paths.append(path)
        except Exception as error:  # noqa: BLE001 - a report problem must not stop the run
            logger.error(f"{ENTITY_REPORTS_DIR}/{path.name} could not be written: {error!r}")
