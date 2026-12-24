"""Layout of a run folder: names of the files and folders the run writes.

<output>/<run>/
    run.log                            messages of the run
    input_checks.csv                   every error and warning of the inputs
    summary.xlsx                       one row per peril, STEC, every issue
    report.html                        report of the run (reports/<entity>.html: one per entity)
    inputs_snapshot/                   copy of the input folder (traceability, previous year of
                                       the next year-on-year analysis)
    <peril folder>/
        calibration/  frequency.csv, Severity_<LoB>.csv (+ Severity_<LoB>_table.csv for a
                      custom LoB), fitting_errors.csv
        backtests/    scenarios.csv, correlations.csv, aep_oep_full_size.csv,
                      aep_oep_catfile.csv, downsizing.csv, stec.csv
        catfile/      ReMetrica catfile (R name and format), optional full-size catfile
        plots/        AEP / OEP of the full simulation and of the catfile (optional)
        yoy/          yoy.csv, yoy_changes.csv (year-on-year analysis)
        result_report.xlsx
"""

SNAPSHOT_DIR = "inputs_snapshot"        # copy of the input folder in a run folder (not read as perils)
CHECKS_FILE = "input_checks.csv"
SUMMARY_FILE = "summary.xlsx"
REPORT_FILE = "report.html"
ENTITY_REPORTS_DIR = "reports"           # one report.html per entity (runs of several entities)

CALIBRATION_DIR = "calibration"
BACKTESTS_DIR = "backtests"
CATFILE_DIR = "catfile"
PLOTS_DIR = "plots"
STEC_FILE = "stec.csv"
EXCEL_REPORT_FILE = "result_report.xlsx"
YOY_DIR = "yoy"
YOY_FILE = "yoy.csv"
YOY_CHANGES_FILE = "yoy_changes.csv"
