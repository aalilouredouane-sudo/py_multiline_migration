"""Layout of a run folder: names of the files and folders the run writes.

<output>/<run>/
    report.html                        report of the run
    reports/<entity>.html              one report per entity (runs of several entities)
    summary.xlsx                       one row per peril, STEC, year-on-year, every issue
    catfiles/                          every ReMetrica catfile of the run (the deliverable)
    details/                           technical tables of every peril, one file per table:
        calibration_frequency.csv      frequency law of each peril
        calibration_severity.csv       severity law and ReMetrica parameters of each LoB
        calibration_fits.csv           fitting error of every law tried for each LoB
        calibration_custom_tables.csv  percentile tables of the custom LoBs
        backtest_scenarios.csv         simulated against scenario losses
        backtest_correlations.csv      simulated against input correlations
        backtest_downsizing.csv        full simulation against catfile, statistic by statistic
        curves.csv                     AEP / OEP and their TVaR, full simulation and catfile
        stec.csv                       mean, AEP 200, STEC and TVaR AEP 200 of each column
        yoy.csv, yoy_changes.csv       year-on-year analysis (with a previous year)
        <peril>/                       result_report.xlsx; full-size catfile (optional)
    logs/
        run.log                        messages of the run
        input_checks.csv               every error and warning of the inputs
    inputs_snapshot/                   copy of the input folder (traceability, previous year of
                                       the next year-on-year analysis)

<peril> is the name of the peril: its folder relative to the input folder (e.g. AXA France/Marine).
Every table of details/ starts with the columns entity and peril.
"""

SNAPSHOT_DIR = "inputs_snapshot"        # copy of the input folder in a run folder (not read as perils)
REPORT_FILE = "report.html"
ENTITY_REPORTS_DIR = "reports"           # one report.html per entity (runs of several entities)
SUMMARY_FILE = "summary.xlsx"

CATFILES_DIR = "catfiles"
DETAILS_DIR = "details"
LOGS_DIR = "logs"
RUN_LOG_FILE = f"{LOGS_DIR}/run.log"
CHECKS_FILE = f"{LOGS_DIR}/input_checks.csv"

# details/<peril>/
EXCEL_REPORT_FILE = "result_report.xlsx"

# Tables of details/ (file stem: name of the table)
FREQUENCY_TABLE = "calibration_frequency"
SEVERITY_TABLE = "calibration_severity"
FITS_TABLE = "calibration_fits"
CUSTOM_TABLE = "calibration_custom_tables"
SCENARIOS_TABLE = "backtest_scenarios"
CORRELATIONS_TABLE = "backtest_correlations"
DOWNSIZING_TABLE = "backtest_downsizing"
CURVES_TABLE = "curves"
STEC_TABLE = "stec"
YOY_TABLE = "yoy"
YOY_CHANGES_TABLE = "yoy_changes"


def table_path(output_dir, table):
    """details/<table>.csv of a run folder."""
    return output_dir / DETAILS_DIR / f"{table}.csv"


def peril_details_dir(output_dir, name):
    """details/<peril>/ of a run folder."""
    return output_dir / DETAILS_DIR / name
