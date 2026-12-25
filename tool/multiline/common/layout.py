"""Names of the files of the input folder, and layout of a run folder (files and folders the run writes).

<outputs>/<run>_<date>/      (calibration run: python main.py <inputs> <outputs> calibration)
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
        curves.csv                     AEP / OEP of the full simulation and of the catfile
        stec.csv                       mean, AEP 200 and STEC of each column
        yoy.csv, yoy_changes.csv       year-on-year analysis (with a previous year)
        <peril>/                       result_report.xlsx; full-size catfile (optional)
    logs/
        run.log                        messages of the run
        input_checks.csv               every error and warning of the inputs
    inputs_snapshot/                   copy of the input folder (traceability, previous year of
                                       the next year-on-year analysis)

Decision helper run (python main.py <inputs> <outputs> decision-helper), <outputs>/<run>_decision_helper_<date>/:
    decision_helper.html               what each severity law implies for each scenario LoB, law proposed
    decision_helper.xlsx               the same in Excel (sheets Read me, LoBs, Laws)
    proposed_inputs/<peril>/Distributions_LoB.csv   law proposed for each LoB, to copy into the inputs
    details/decision_helper_lobs.csv   one row per LoB (current and proposed law, spread, flags)
    details/decision_helper_laws.csv   one row per LoB and law (mean, OEP at the report return periods...)
    logs/run.log, logs/input_checks.csv

<peril> is the name of the peril: its folder relative to the input folder (e.g. AXA France/Marine).
Every table of details/ starts with the columns entity and peril.
"""

# ---------------------------------------------------------------------------------- input folder
# Names of the input files, defined here only (every module imports them from here).
PARAMETERS_FILE = "parameters.xlsx"                                 # at the root of the input folder
# In each peril folder:
MISS_FACTORS_FILE = "Multiline_miss_factors.csv"                    # marks a peril folder
CORRELATION_FILE = "Multiline_severity_correlation_matrix.csv"
SCENARIOS_FILE = "Multiline_loss_scenarios.csv"
DISTRIBUTIONS_FILE = "Distributions_LoB.csv"
CUSTOM_FILE = "Multiline_loss_custom.csv"                           # optional
MAPPING_FILE = "LoB_mapping_previous_year.csv"                      # optional, year-on-year

# ------------------------------------------------------------------------------------ run folder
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


# Decision helper run
DECISION_RUN_SUFFIX = "decision_helper"
DECISION_REPORT_FILE = "decision_helper.html"
DECISION_EXCEL_FILE = "decision_helper.xlsx"
DECISION_LOBS_TABLE = "decision_helper_lobs"
DECISION_LAWS_TABLE = "decision_helper_laws"
PROPOSED_INPUTS_DIR = "proposed_inputs"
