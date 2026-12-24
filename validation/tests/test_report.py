"""Automatic report: report.html of the run and result_report.xlsx of each peril (phase 6)."""

import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import openpyxl
import pandas as pd

from multiline.common.layout import ENTITY_REPORTS_DIR, EXCEL_REPORT_FILE, REPORT_FILE
from multiline.downsizing.backtest import CATFILE_RETURN_PERIODS
from multiline.reporting.content import (CHART_POINTS, KEY_RETURN_PERIOD, LIMITATIONS_FILE, SUMMARY_RETURN_PERIODS,
                                         chart_return_periods, read_limitations)
from multiline.reporting.html import _json, template, write_html_report
from multiline.reporting import reports
from multiline.run.orchestration import run
from multiline.simulation.losses import CURVE_RETURN_PERIODS, TOTAL
from tests.builders import BASE_CUSTOM, modified_lobs, write_peril, write_run_settings
from tests.evidence import TraceableTestCase

# "Summary AOP OEP" sheet of the R Result Report template, cells G5:G28
# (R tool, 02_functions/0_templates/P_XXX_S6_M_ManMade_Result_report_.xlsx)
R_SUMMARY_RETURN_PERIODS = [2, 3, 5, 7, 10, 11, 13, 14, 17, 20, 25, 33, 50, 100, 111, 125, 143, 167, 200, 250, 333,
                            500, 1000, 2000]
SVG_NAMESPACE = "http://www.w3.org/2000/svg"


def report_data(html_path):
    """The JSON embedded in report.html."""
    text = Path(html_path).read_text(encoding="utf-8")
    match = re.search(r'<script id="report-data" type="application/json">(.*?)</script>', text, re.S)
    return json.loads(match.group(1))


def quiet_run(inputs, output):
    """run() with its log captured (as assertLogs does in the tests)."""
    with unittest.TestCase().assertLogs("multiline", level="INFO") as logs:
        exit_code = run(inputs, output_dir=output)
    return exit_code, logs.output


class _MixedRun(TraceableTestCase):
    """One run shared by the content tests: two valid perils and one in error.

    first: a custom LoB, LoBs listed in another order in the correlation file, Hull PML 60 M
    (reached by the fitted laws before RP 2,000); second: 2 events a year (AEP and OEP differ).
    """

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        inputs = Path(cls.tmp.name) / "inputs"
        write_peril(inputs / "first", custom=BASE_CUSTOM, lobs=modified_lobs(Hull={"pml": 6e7}),
                    order={"corr": ["Property", "Hull", "Cargo", "Liability"]})
        write_peril(inputs / "second", parameters={"zone": "Germany", "first_event_id": 500_001,
                                                   "frequency_mean": 2.0, "frequency_variance": 2.0})
        write_peril(inputs / "bad", parameters={"zone": "Spain"}, lobs=modified_lobs(Hull={"loss2": 1e6}))
        write_run_settings(inputs, {"simulated_years": 10_000, "catfile_years": 1_000, "plots": "No"})
        cls.output = Path(cls.tmp.name) / "out"
        cls.exit_code, cls.log = quiet_run(inputs, cls.output)
        cls.data = report_data(cls.output / REPORT_FILE)
        cls.perils = {peril["name"]: peril for peril in cls.data["perils"]}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()


class TestReportScope(TraceableTestCase):
    def test_return_periods(self):
        """[RPT-001] The report shows the return periods of the R Result Report

        Purpose: the users compare the new report with the R Result Report they know:
            the AEP / OEP summary table must give the same return periods.
        Source: R Result Report template, sheet "Summary AOP OEP", cells G5:G28;
            multiline.simulation.CURVE_RETURN_PERIODS and downsizing.CATFILE_RETURN_PERIODS
            (the return periods computed in phases 4 and 5).
        Expected: SUMMARY_RETURN_PERIODS = the 24 R return periods 2 ... 2,000; key return
            period 200 among them; chart return periods strictly increasing from 1 to 2,000,
            at most CHART_POINTS + 1 points; every summary and chart return period is one of
            the computed curves of the full simulation and of the catfile (no interpolation).
        """
        self.check_equal("summary return periods = R template", SUMMARY_RETURN_PERIODS, R_SUMMARY_RETURN_PERIODS)
        self.check_true("key return period 200 in the summary", KEY_RETURN_PERIOD in SUMMARY_RETURN_PERIODS)
        chart = chart_return_periods()
        self.check_equal("chart from 1 to 2,000", (chart[0], chart[-1]), (1, 2000))
        self.check_true("chart strictly increasing", all(a < b for a, b in zip(chart, chart[1:])))
        self.check_true("chart points", len(chart) <= CHART_POINTS + 1, len(chart))
        for name, grid in (("full simulation", CURVE_RETURN_PERIODS), ("catfile", CATFILE_RETURN_PERIODS)):
            computed = {float(rp) for rp in grid}
            self.check_true(f"summary RPs computed on the {name}",
                            all(float(rp) in computed for rp in SUMMARY_RETURN_PERIODS))
            self.check_true(f"chart RPs computed on the {name}", all(float(rp) in computed for rp in chart))

    def test_json_is_safe_in_the_page(self):
        """[RPT-002] The report data cannot break out of the page

        Purpose: entity, peril and LoB names and file paths are free text written by the
            users; they are shown as text and can never be read as HTML or script.
        Source: HTML specification (a "</script>" inside a script element ends it);
            multiline/reporting/assets/report.js (DOM built with textContent only).
        Expected: _json of a text holding </script>, <!--, & and quotes has no <, > or &
            and reads back identical; a report whose run name and peril name hold
            "</script><img src=x onerror=alert(1)>" has as many "</script>" as the template
            and its JSON reads back that name unchanged; NaN is refused (the report data
            replaces it by null); the page script never uses innerHTML, outerHTML,
            insertAdjacentHTML, document.write or eval.
        """
        hostile = '</script><!--&"\' <b>'
        encoded = _json({"name": hostile})
        self.check_true("no <, > or & in the JSON", not set("<>&") & set(encoded), encoded)
        self.check_equal("JSON reads back", json.loads(encoded), {"name": hostile})
        name = "</script><img src=x onerror=alert(1)>"
        with tempfile.TemporaryDirectory() as tmp:
            path = write_html_report(Path(tmp) / "report.html",
                                     {"title": "Man-made multiline model - run report", "run_name": name,
                                      "perils": [{"name": name, "status": "ERROR", "issues": []}],
                                      "limitations": [], "run_issues": []})
            text = path.read_text(encoding="utf-8")
            self.check_equal("</script> count", text.count("</script>"), template().count("</script>"))
            self.check_equal("names read back", report_data(path)["perils"][0]["name"], name)
        with self.assertRaises(ValueError):
            _json({"value": float("nan")})
        self.check_true("NaN refused", True)
        script = template().split("<script>", 1)[1]
        for unsafe in (".innerHTML", ".outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            self.check_true(f"no {unsafe} in the page script", unsafe not in script)

    def test_limitations(self):
        """[RPT-003] The report lists the model limitations of tool/docs/limitations.md

        Purpose: the limitations known at migration time travel with every run, so the
            reader of the results sees them.
        Source: tool/docs/limitations.md (markdown table Topic | Limitation | Consequence).
        Expected: one row per data row of the table (header and separator skipped),
            each with a topic, a limitation and a consequence, markdown bold and code
            marks removed; a missing file gives an empty list (the run goes on).
        """
        lines = [line for line in LIMITATIONS_FILE.read_text(encoding="utf-8").splitlines() if line.startswith("|")]
        rows = read_limitations()
        self.check_equal("rows", len(rows), len(lines) - 2)
        self.check_true("rows found", len(rows) > 0)
        self.check_true("three fields filled", all(all(row[key] for key in ("topic", "limitation", "consequence"))
                                                   for row in rows))
        self.check_true("no markdown marks", not any("**" in value or "`" in value
                                                     for row in rows for value in row.values()))
        self.check_equal("missing file", read_limitations(Path("does/not/exist.md")), [])


class TestReportContent(_MixedRun):
    def test_html_report_is_self_contained(self):
        """[RPT-004] A run writes one self-contained report.html for all its perils

        Purpose: the entities open the report offline, from a shared folder or an e-mail,
            without any server or internet access.
        Source: phase 6 decisions of 2026-12-21 (one report per run, interactive charts).
        Expected: report.html at the run root; no external resource (no <link>, no
            src= / href= to a URL, the only URL is the SVG namespace); the embedded JSON
            reads back with the run settings (10,000 simulated years, 1,000 catfile years,
            seed 20240101), the three perils first, second and bad, and the limitations;
            log line "Run report: <path>".
        """
        path = self.output / REPORT_FILE
        self.check_true("report.html written", path.is_file())
        text = path.read_text(encoding="utf-8")
        self.check_true("no <link>", "<link" not in text)
        self.check_true("no external src / href", not re.search(r'(src|href)\s*=\s*["\']?(https?:)?//', text))
        self.check_equal("only URL: SVG namespace", sorted(set(re.findall(r"https?://[^\s\"'`)]+", text))),
                         [SVG_NAMESPACE])
        settings = self.data["settings"]
        self.check_equal("settings", (settings["simulated_years"], settings["catfile_years"], settings["seed"]),
                         (10_000, 1_000, 20240101))
        self.check_equal("perils", sorted(self.perils), ["bad", "first", "second"])
        self.check_equal("limitations", len(self.data["limitations"]), len(read_limitations()))
        self.check_true("log line", any(f"Run report: {path}" in line for line in self.log))

    def test_figures_equal_the_backtest_files(self):
        """[RPT-005] The report shows the figures of the catfile and of the full simulation

        Purpose: the report is a view of the results, never a second computation: its
            figures must be those of the backtest files (proven against R in phase 5).
        Source: <peril>/backtests/stec.csv, aep_oep_catfile.csv, aep_oep_full_size.csv
            (phase 5).
        Expected: for the perils first and second, exactly (no tolerance): key figures
            STEC, AEP 200 and mean = row Total_Loss of stec.csv (catfile); OEP 200 = OEP of
            Total_Loss at RP 200 of aep_oep_catfile.csv; for every column (total and each
            LoB) and the 24 summary return periods, AEP and OEP of the catfile and of the
            full simulation = the backtest files; for the peril second (2 events a year)
            the key OEP 200 differs from the AEP 200 (the check tells the two curves apart); STEC of the full simulation = stec.csv;
            columns in the catfile order (total first, then the correlation file order).
        """
        for name in ("first", "second"):
            report = self.perils[name]
            folder = self.output / name / "backtests"
            stec = pd.read_csv(folder / "stec.csv", float_precision="round_trip").set_index("column")
            catfile = pd.read_csv(folder / "aep_oep_catfile.csv", float_precision="round_trip")
            full = pd.read_csv(folder / "aep_oep_full_size.csv", float_precision="round_trip")
            key = report["key"]
            self.check_equal(f"{name}: key STEC / AEP 200 / mean", (key["stec"], key["aep_200"], key["mean"]),
                             tuple(stec.loc[TOTAL, ["catfile_stec", "catfile_aep_200", "catfile_mean"]]))
            oep = catfile[(catfile["curve"] == "OEP") & (catfile["RP"] == KEY_RETURN_PERIOD)][TOTAL].item()
            self.check_equal(f"{name}: key OEP 200", key["oep_200"], oep)
            if name == "second":
                self.check_true("second: OEP 200 differs from AEP 200", key["oep_200"] < key["aep_200"])
            self.check_equal(f"{name}: columns", report["columns"], [TOTAL, *report["lob_order"]])
            self.check_equal(f"{name}: columns of the catfile file", report["columns"], list(catfile.columns[2:]))
            mismatches = 0
            for column in report["columns"]:
                for curve in ("AEP", "OEP"):
                    for kind, frame in (("catfile", catfile), ("full", full)):
                        rows = frame[frame["curve"] == curve].set_index("RP")[column]
                        expected = [rows.loc[float(rp)] for rp in SUMMARY_RETURN_PERIODS]
                        mismatches += report["summary"][column][f"{curve}_{kind}"] != expected
            self.check_equal(f"{name}: summary tables different from the backtest files", mismatches, 0)
            full_stec = {row["column"]: row["full"] for row in report["stec"]}
            self.check_true(f"{name}: STEC of the full simulation",
                            all(full_stec[column] == list(stec.loc[column, ["full_size_mean", "full_size_aep_200",
                                                                            "full_size_stec"]])
                                for column in report["columns"]))

    def test_calibration_content(self):
        """[RPT-006] The report shows the calibration of every LoB with the OEP of the fitted laws

        Purpose: replaces the R calibration plots (trace.scenarios, trace.fitted.models):
            the reader sees the scenarios, the OEP of each fitted law and the OEP of the
            simulation, and which law is used.
        Source: R 2-scenarios_graphicalfunctions.R (OEP of each law up to RP 2,000);
            <peril>/calibration/fitting_errors.csv (phase 5).
        Expected: peril first: one entry per LoB in the catfile order; scenario LoBs: the
            two scenarios of the inputs, 4 fits with exactly one chosen law equal to the
            law of fitting_errors.csv, a curve per law fitted without error, no curve value
            above the PML and the curves of Hull (PML 60 M) reaching it, return periods from just above the smallest feasible return period
            to 2,000; custom LoB Cargo: the percentile table and a single curve; simulated
            OEP = the full-simulation OEP of the LoB at the chart return periods.
        """
        report = self.perils["first"]
        errors = pd.read_csv(self.output / "first" / "calibration" / "fitting_errors.csv")
        self.check_equal("LoBs in catfile order", [lob["name"] for lob in report["lobs"]], report["lob_order"])
        full = pd.read_csv(self.output / "first" / "backtests" / "aep_oep_full_size.csv", float_precision="round_trip")
        full_oep = full[full["curve"] == "OEP"].set_index("RP")
        inputs = {lob["name"]: lob for lob in report["lob_inputs"]}
        for lob in report["lobs"]:
            name, chart = lob["name"], lob["chart"]
            if lob["custom"]:
                self.check_true(f"{name}: percentile table", len(lob["table"]["loss"]) > 0)
                self.check_equal(f"{name}: one curve", list(chart["laws"]), [lob["law"]])
            else:
                self.check_equal(f"{name}: scenarios", lob["scenarios"],
                                 [[inputs[name]["rp1"], inputs[name]["loss1"]],
                                  [inputs[name]["rp2"], inputs[name]["loss2"]]])
                chosen = [fit["law"] for fit in lob["fits"] if fit["chosen"]]
                self.check_equal(f"{name}: one chosen law", chosen, [lob["law"]])
                self.check_equal(f"{name}: curves of the laws fitted", sorted(chart["laws"]),
                                 sorted(fit["law"] for fit in lob["fits"] if fit["ok"]))
                self.check_equal(f"{name}: fits", len(lob["fits"]), 4)
            csv_chosen = errors[(errors["lob"] == name) & (errors["chosen"] == "yes")]
            self.check_equal(f"{name}: law of fitting_errors.csv", len(csv_chosen), 1)
            rps = chart["return_periods"]
            self.check_true(f"{name}: return periods up to 2,000",
                            rps[0] > max(1.0, lob["minimum_return_period"]) and abs(rps[-1] - 2000) < 1e-9)
            self.check_true(f"{name}: curves capped at the PML",
                            all(value is None or value <= lob["pml"] * (1 + 1e-12)
                                for values in chart["laws"].values() for value in values))
            if name == "Hull":
                self.check_true("Hull: curves reach the PML of 60 M",
                                any(values and max(v for v in values if v is not None) == lob["pml"] == 6e7
                                    for values in chart["laws"].values()))
            expected = [full_oep.loc[float(rp), name] for rp in chart["simulated_return_periods"]]
            self.check_equal(f"{name}: simulated OEP", chart["simulated"], expected)

    def test_peril_in_error(self):
        """[RPT-007] A peril in error is shown in the report with its issues

        Purpose: the report gives the full picture of the run: a peril that could not
            run is listed with the reasons, and gets no result report.
        Source: migration plan (no blocking error, every issue reported).
        Expected: exit code 1 (one peril in error); peril bad: status ERROR, issue
            CHK-SCENARIO-VALUES with its message, no figures, no result_report.xlsx;
            perils first and second: status WARNING (only SIM-PRECISION warnings, expected
            with 10,000 simulated years) and their key figures.
        """
        self.check_equal("exit code", self.exit_code, 1)
        bad = self.perils["bad"]
        self.check_equal("bad: status", bad["status"], "ERROR")
        self.check_true("bad: CHK-SCENARIO-VALUES",
                        any(issue["code"] == "CHK-SCENARIO-VALUES" and issue["message"] for issue in bad["issues"]))
        self.check_true("bad: no figures", "key" not in bad and "summary" not in bad)
        self.check_true("bad: no result report", not (self.output / "bad" / EXCEL_REPORT_FILE).exists())
        for name in ("first", "second"):
            self.check_equal(f"{name}: status", self.perils[name]["status"], "WARNING")
            self.check_equal(f"{name}: warnings", {issue["code"] for issue in self.perils[name]["issues"]},
                             {"SIM-PRECISION"})
            self.check_true(f"{name}: key figures", self.perils[name]["key"]["stec"] > 0)

    def test_excel_report(self):
        """[RPT-008] Each peril gets a clean result_report.xlsx with its key figures

        Purpose: replaces the R Result Report (Excel) with a short report in the style of
            the AXA nuclear model report: header, executive summary in millions, results,
            return periods with a chart, inputs, calibration, backtests; the chart data in
            a second sheet; no raw data and no copy of the catfile.
        Source: phase 6 decisions of 2026-12-21; NU_CAT_Result_Report (layout); R
            4-create_output.R (sheets Raw data, Raw data2, Catfile dropped).
        Expected: peril first: sheets Report and Data only; header ENTITY, PERIL, ZONE,
            CURRENCY, YEAR, STATUS with AXA France, Aviation, France, EUR, 2027, WARNING;
            FY2027 STEC, 200y AEP and 200y OEP = key figures / 1,000,000; one chart on the
            Report sheet; the Data sheet holds the 24 + chart return periods of the curves.
        """
        path = self.output / "first" / EXCEL_REPORT_FILE
        workbook = openpyxl.load_workbook(path)
        self.check_equal("sheets", workbook.sheetnames, ["Report", "Data"])
        sheet = workbook["Report"]
        cells = [[value for value in row if value is not None] for row in sheet.iter_rows(values_only=True)]
        cells = [row for row in cells if row]
        self.check_equal("header", cells[0], ["ENTITY", "PERIL", "ZONE", "CURRENCY", "YEAR", "STATUS"])
        self.check_equal("header values", cells[1], ["AXA France", "Aviation", "France", "EUR", 2027, "WARNING"])
        key = self.perils["first"]["key"]
        found = {row[0]: row[1] for row in cells if len(row) >= 2 and isinstance(row[0], str)}
        for label, value in (("FY2027 STEC", key["stec"]), ("FY2027 200y AEP", key["aep_200"]),
                             ("FY2027 200y OEP", key["oep_200"])):
            self.check_close(label, found[label], value / 1e6, rel_tol=1e-15)
        self.check_equal("charts", len(sheet._charts), 1)
        data_values = {cell for row in workbook["Data"].iter_rows(values_only=True) for cell in row
                       if isinstance(cell, (int, float))}
        self.check_true("Data sheet holds the chart return periods",
                        set(chart_return_periods()) <= data_values)


class TestReportFailures(TraceableTestCase):
    def _run_with(self, patches):
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            write_peril(inputs / "first")
            write_run_settings(inputs, {"simulated_years": 10_000, "catfile_years": 1_000, "plots": "No"})
            output = Path(tmp) / "out"
            with mock.patch.multiple(reports, **patches):
                exit_code, log = quiet_run(inputs, output)
            files = {"report": (output / REPORT_FILE).is_file(),
                     "excel": (output / "first" / EXCEL_REPORT_FILE).is_file(),
                     "catfile": any((output / "first" / "catfile").glob("*.csv")),
                     "summary": (output / "summary.xlsx").is_file()}
            data = report_data(output / REPORT_FILE) if files["report"] else None
            return exit_code, log, files, data

    def test_report_failures_do_not_stop_the_run(self):
        """[RPT-009] A report that cannot be written is logged and never stops the run

        Purpose: the catfile is the deliverable: a problem in the report (a bug, a file
            open in Excel, a full disk) must not cost the results of the run.
        Source: migration plan (controls that avoid useless crashes).
        Expected: (a) write_excel_report fails: exit code 0, error "result_report.xlsx
            could not be written" in the log, report.html, catfile and summary.xlsx
            written; (b) write_html_report fails: exit code 0, error "report.html could
            not be written" and no "Run report:" line in the log, result_report.xlsx,
            catfile and summary.xlsx written;
            (c) build_peril_report fails: exit code 0, error "report content could not be
            built", report.html written with the peril listed (status ERROR), no
            result_report.xlsx, catfile written.
        """
        def failing(*args, **kwargs):
            raise OSError("disk full")

        exit_code, log, files, _ = self._run_with({"write_excel_report": failing})
        self.check_equal("(a) exit code", exit_code, 0)
        self.check_true("(a) error logged", any(f"{EXCEL_REPORT_FILE} could not be written" in line for line in log))
        self.check_equal("(a) files", files, {"report": True, "excel": False, "catfile": True, "summary": True})

        exit_code, log, files, _ = self._run_with({"write_html_report": failing})
        self.check_equal("(b) exit code", exit_code, 0)
        self.check_true("(b) error logged", any(f"{REPORT_FILE} could not be written" in line for line in log))
        self.check_true("(b) no Run report line", not any("Run report:" in line for line in log))
        self.check_equal("(b) files", files, {"report": False, "excel": True, "catfile": True, "summary": True})

        exit_code, log, files, data = self._run_with({"build_peril_report": failing})
        self.check_equal("(c) exit code", exit_code, 0)
        self.check_true("(c) error logged", any("report content could not be built" in line for line in log))
        self.check_equal("(c) files", files, {"report": True, "excel": False, "catfile": True, "summary": True})
        self.check_equal("(c) peril listed", [(p["name"], p["status"]) for p in data["perils"]], [("first", "ERROR")])


if __name__ == "__main__":
    unittest.main()


class TestEntityReports(TraceableTestCase):
    def test_one_report_per_entity(self):
        """[RPT-010] One report per entity next to the run report

        Purpose: a run of several entities gives one report.html for the whole run, heavy with all
            the perils; each entity also gets a report of its own perils only (request of
            2026-12-23), to read or send without the others.
        Source: multiline/reporting/reports.py (write_entity_reports), README section outputs.
        Expected: run of 3 perils of 2 entities (AXA France: 2 perils, one with an input error;
            AXA Germany: 1 peril): report.html has the 3 perils; reports/AXA France.html has the 2
            French perils only, its title names the entity, it is marked as the report of one
            entity (the peril names are shown without the entity folder), the run issues are kept;
            reports/AXA Germany.html has the German peril only; the log gives the folder; a run of
            one entity writes no reports folder; the peril in error carries its entity (row of
            parameters.xlsx), in the run report too.
        """
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            write_peril(inputs / "France_Aviation")
            write_peril(inputs / "France_Marine", parameters={"peril": "Marine"},
                        lobs=modified_lobs(Hull={"loss2": 1e6}))
            write_peril(inputs / "Germany_Aviation", parameters={"entity": "AXA Germany", "zone": "Germany"})
            write_run_settings(inputs, {"simulated_years": 10_000, "catfile_years": 1_000, "plots": "No"})
            output = Path(tmp) / "out"
            _, log = quiet_run(inputs, output)
            run_data = report_data(output / REPORT_FILE)
            self.check_equal("run report: every peril", sorted(p["name"] for p in run_data["perils"]),
                             ["France_Aviation", "France_Marine", "Germany_Aviation"])
            marine = next(p for p in run_data["perils"] if p["name"] == "France_Marine")
            self.check_equal("peril in error: entity from parameters.xlsx", marine.get("entity"), "AXA France")
            files = sorted(path.name for path in (output / ENTITY_REPORTS_DIR).iterdir())
            self.check_equal("one file per entity", files, ["AXA France.html", "AXA Germany.html"])
            france = report_data(output / ENTITY_REPORTS_DIR / "AXA France.html")
            self.check_equal("AXA France: its perils only", sorted(p["name"] for p in france["perils"]),
                             ["France_Aviation", "France_Marine"])
            self.check_true("AXA France: title names the entity", france["title"].endswith("AXA France"))
            self.check_equal("AXA France: report of one entity (peril names without the entity folder)",
                             france.get("entity"), "AXA France")
            self.check_true("run report: not an entity report", "entity" not in run_data)
            self.check_equal("AXA France: run issues kept", france["run_issues"], run_data["run_issues"])
            germany = report_data(output / ENTITY_REPORTS_DIR / "AXA Germany.html")
            self.check_equal("AXA Germany: its peril only", [p["name"] for p in germany["perils"]],
                             ["Germany_Aviation"])
            self.check_true("log gives the folder", any("Reports by entity" in line for line in log))

            single = Path(tmp) / "single"
            write_peril(single / "Aviation")
            write_run_settings(single, {"simulated_years": 10_000, "catfile_years": 1_000, "plots": "No"})
            quiet_run(single, Path(tmp) / "out_single")
            self.check_true("one entity: no reports folder",
                            not (Path(tmp) / "out_single" / ENTITY_REPORTS_DIR).exists())
