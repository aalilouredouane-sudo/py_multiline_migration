"""Year-on-year analysis, phase Y4: outputs of the steps (CSV tables, Excel waterfall, HTML tab,
summary sheet) and the run without previous year."""

import json
import math
import tempfile
import time
import unittest
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

from multiline.pipeline import run
from multiline.simulation import TOTAL
from multiline.yoy import STEPS
from multiline.yoy_outputs import (CHANGE_HEADER, FIGURE_HEADER, NOTES, YOY_CHANGES_FILE, YOY_DIR, YOY_FILE)
from tests.builders import write_peril, write_run_settings
from tests.evidence import TraceableTestCase
from tests.test_yoy import YEARS, every_group_changed
from tests.test_yoy_inputs import write_previous_peril

STEP_IDS = ["0a"] + [step.id for step in STEPS]
LOBS = ["Cargo", "Hull", "Liability", "Marine", "Property"]


def report_data(path):
    """JSON content of report.html."""
    html = Path(path).read_text(encoding="utf-8")
    start = html.index('<script id="report-data" type="application/json">')
    start = html.index(">", start) + 1
    return json.loads(html[start:html.index("</script>", start)])


def sheet_values(path, sheet):
    workbook = load_workbook(path)
    return [[cell for cell in row] for row in workbook[sheet].iter_rows(values_only=True)]


class TestYoyOutputs(TraceableTestCase):
    """One previous year run, then the N run with and without previous year folder (shared by the tests)."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        root = cls.root = Path(cls._tmp.name)
        previous, current = every_group_changed()
        write_previous_peril(root / "inputs_2026" / "Aviation", **previous)
        write_run_settings(root / "inputs_2026", YEARS)
        cls.exit_previous = run(root / "inputs_2026", output_dir=root / "out_2026", workers=1)
        write_peril(root / "inputs_2027" / "Aviation", **current)
        write_run_settings(root / "inputs_2027", {**YEARS, "previous_year_inputs": str(root / "out_2026" /
                                                                                       "inputs_snapshot")})
        started = time.perf_counter()
        cls.exit_with = run(root / "inputs_2027", output_dir=root / "with_yoy", workers=1)
        cls.seconds_with = time.perf_counter() - started
        write_run_settings(root / "inputs_2027", {"previous_year_inputs": ""})
        started = time.perf_counter()
        cls.exit_without = run(root / "inputs_2027", output_dir=root / "without_yoy", workers=1)
        cls.seconds_without = time.perf_counter() - started
        cls.with_yoy, cls.without = root / "with_yoy", root / "without_yoy"

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def check_runs(self):
        self.check_equal("previous year run: exit code", self.exit_previous, 0)
        self.check_equal("N run with year-on-year: exit code", self.exit_with, 0)
        self.check_equal("N run without year-on-year: exit code", self.exit_without, 0)

    def stec(self, run_folder, column=TOTAL):
        report = pd.read_csv(run_folder / "Aviation" / "backtests" / "stec.csv").set_index("column")
        return float(report.loc[column, "catfile_stec"])

    def test_csv_tables(self):
        """[YOY-021] yoy.csv and yoy_changes.csv content

        Purpose: the figures and the effects of every step, and what changed, are written for
            each peril as plain tables (docs/yoy.md section 6).
        Source: docs/yoy.md section 6; multiline/yoy_outputs.py.
        Expected: in <peril>/yoy: yoy.csv with its header, one row per step (0a to 9) and column
            (total and the 5 LoBs of N-1 and N); total STEC of 0a = stec.csv of the previous run
            (relative 1e-13: the catfile has 15 significant digits) and of step 9 = stec.csv of the
            N run (to the last digit); 0b + effects = N (relative
            1e-9); Property (removed) without figures after step 1, its effect at step 1 = minus
            its figure; Marine (added) without figures before step 9; yoy_changes.csv lists the
            changes of every step (LoB removed, frequency, miss factor, PML, threshold, scenarios,
            law, correlation, LoB added, published catfile) and none for step 0c.
        """
        self.check_runs()
        folder = self.with_yoy / "Aviation" / YOY_DIR
        figures = pd.read_csv(folder / YOY_FILE, dtype={"step": str}, keep_default_na=True)
        self.check_equal("yoy.csv header", list(figures.columns), FIGURE_HEADER)
        self.check_equal("steps", list(dict.fromkeys(figures["step"])), STEP_IDS)
        self.check_equal("columns", sorted(set(figures["column"])), sorted([TOTAL] + LOBS))
        self.check_equal("rows", len(figures), len(STEP_IDS) * (1 + len(LOBS)))
        total = figures[figures["column"] == TOTAL].set_index("step")
        self.check_close("0a total STEC = previous stec.csv", total.loc["0a", "STEC"], self.stec(self.root / "out_2026"),
                         rel_tol=1e-13)
        self.check_equal("9 total STEC = N stec.csv", total.loc["9", "STEC"], self.stec(self.with_yoy))
        self.check_close("0b + effects = N", total.loc["0b", "STEC"] + total["effect on STEC"].iloc[2:].sum(),
                         total.loc["9", "STEC"], rel_tol=1e-9)
        prop = figures[figures["column"] == "Property"].set_index("step")
        self.check_true("Property: no figures after step 1", prop.loc[STEP_IDS[3]:, "STEC"].isna().all())
        self.check_equal("Property: effect at step 1", prop.loc["1", "effect on STEC"], -prop.loc["0c", "STEC"])
        marine = figures[figures["column"] == "Marine"].set_index("step")
        self.check_true("Marine: no figures before step 9", marine.loc[:"8", "STEC"].isna().all())
        self.check_equal("Marine: effect at step 9", marine.loc["9", "effect on STEC"], marine.loc["9", "STEC"])
        self.check_true("0c not computed, 1 computed", total.loc["0c", "computed"] == "no"
                        and total.loc["1", "computed"] == "yes" and total.loc["0a", "computed"] == "published")

        changes = pd.read_csv(folder / YOY_CHANGES_FILE, dtype=str, keep_default_na=False)
        self.check_equal("yoy_changes.csv header", list(changes.columns), CHANGE_HEADER)
        found = {(row.step, row.LoB, row.item) for row in changes.itertuples()}
        for expected in [("0a", "", "published figures"), ("1", "Property", "LoB removed"), ("2", "", "frequency"),
                         ("3", "Hull", "miss factor"), ("4", "Hull", "PML"), ("5", "Hull", "threshold"),
                         ("6", "Hull", "scenarios"), ("6", "Cargo", "scenarios"), ("7", "Liability", "severity law"),
                         ("8", "Hull / Liability", "correlations"), ("9", "Marine", "LoB added")]:
            self.check_true(f"change {expected}", expected in found, sorted(found))
        self.check_true("no change at step 0c", "0c" not in set(changes["step"]))
        pml = changes[(changes["step"] == "4")].iloc[0]
        self.check_equal("PML values (full precision)", (float(pml["N-1 value"]), float(pml["N value"])), (2e8, 3e8))
        self.check_equal("frequency values", changes[changes["step"] == "2"].iloc[0]["N value"], "0.12 / 0.15")
        self.check_true("published catfile named", changes.iloc[0]["N-1 value"].endswith(".csv"))

    def test_waterfall_sheet(self):
        """[YOY-022] Waterfall sheet of result_report.xlsx

        Purpose: the move of the total STEC from N-1 to N is shown in the Excel report of the
            peril as in the nuclear report: stacked bars with an invisible base.
        Source: docs/yoy.md section 6; style of the nuclear report (py_euler_contrib).
        Expected: sheet YoY after Report and Data; waterfall table from "N-1 published" (0a total
            STEC in millions) to "N" (N STEC in millions), one bar per step in between; each
            effect bar starts where the previous one ends (base + decrease, or base, = level);
            levels add up to N (relative 1e-9); one stacked bar chart of 4 series (base, increase,
            decrease, total), base without fill; sections steps, STEC by LoB, what changed.
        """
        self.check_runs()
        path = self.with_yoy / "Aviation" / "result_report.xlsx"
        workbook = load_workbook(path)
        self.check_equal("sheets", workbook.sheetnames, ["Report", "Data", "YoY"])
        rows = sheet_values(path, "YoY")
        start = next(i for i, row in enumerate(rows) if row[1] == "Step" and row[2] == "Effect or figure")
        table = []
        for row in rows[start + 1:]:
            if row[1] is None:
                break
            table.append(row[1:7])
        labels = [row[0] for row in table]
        self.check_equal("bars", labels, ["N-1 published", "0b Method"] + [f"{s.id} {s.name}" for s in STEPS[1:]]
                         + ["N"])
        self.check_close("first bar = published STEC", table[0][5], self.stec(self.root / "out_2026") / 1e6,
                         rel_tol=1e-12)
        self.check_close("last bar = N STEC", table[-1][5], self.stec(self.with_yoy) / 1e6, rel_tol=1e-12)
        level = table[0][5]
        for label, value, base, increase, decrease, _ in table[1:-1]:
            self.check_close(f"{label}: bar starts at the level", base + (decrease if value < 0 else 0.0), level,
                             rel_tol=1e-12, abs_tol=1e-9)
            self.check_close(f"{label}: bar height", increase - decrease, value, abs_tol=1e-12)
            level += value
        self.check_close("levels add up to N", level, table[-1][5], rel_tol=1e-9)
        charts = workbook["YoY"]._charts
        self.check_equal("one chart", len(charts), 1)
        chart = charts[0]
        self.check_equal("stacked bars", (chart.tagname, chart.grouping, len(chart.series)), ("barChart", "stacked", 4))
        self.check_true("invisible base", chart.series[0].graphicalProperties.noFill)
        titles = {row[1] for row in rows if row[1]}
        for section in ("STEPS - TOTAL", "STEC BY LOB AND STEP", "WHAT CHANGED"):
            self.check_true(f"section {section}", section in titles)

    def test_html_tab_and_summary(self):
        """[YOY-023] YoY tab of report.html and YoY sheet of summary.xlsx

        Purpose: the year-on-year results are in the run report (tab per peril) and in the run
            summary (one row per peril).
        Source: docs/yoy.md section 6; multiline/report_html.py (yoyBlock); multiline/outputs.py.
        Expected: report.html carries the YoY content of Aviation (previous year, steps 0a to 9,
            waterfall from N-1 published to N, the notes on the Monte Carlo noise of the LoB
            figures at steps 1, 8, 9 and on the frequency of fitted LoBs, the warning YOY-RENAME
            as only issue: a LoB removed and another added) and the
            template builds the Year-on-year tab; summary.xlsx has a YoY sheet with one row:
            status WARNING (YOY-RENAME), published STEC, method effect and effects of the steps adding up to the N
            STEC (relative 1e-9); the run settings list the previous year folders.
        """
        self.check_runs()
        data = report_data(self.with_yoy / "report.html")
        yoy = data["perils"][0]["yoy"]
        self.check_equal("previous year", yoy["previous"], "Aviation")
        self.check_equal("steps", [step["id"] for step in yoy["steps"]], STEP_IDS)
        self.check_equal("waterfall ends", (yoy["waterfall"][0]["label"], yoy["waterfall"][-1]["label"]),
                         ("N-1 published", "N"))
        self.check_true("notes", NOTES["noise"] in yoy["notes"] and NOTES["frequency"] in yoy["notes"])
        self.check_equal("noisy steps", [step["id"] for step in yoy["steps"] if step["noisy"]], ["1", "8", "9"])
        self.check_equal("issues: Property removed and Marine added flagged (possible rename)",
                         [issue["code"] for issue in yoy["issues"]], ["YOY-RENAME"])
        self.check_true("previous year folder in the run settings", data["settings"]["previous_year_inputs"]
                        and data["settings"]["previous_year_inputs"].endswith("inputs_snapshot"))
        html = (self.with_yoy / "report.html").read_text(encoding="utf-8")
        self.check_true("Year-on-year tab in the template", 'label: "Year-on-year"' in html and "function yoyBlock" in html)

        summary = pd.read_excel(self.with_yoy / "summary.xlsx", sheet_name=None)
        self.check_equal("summary sheets", list(summary), ["Perils", "STEC", "Issues", "YoY"])
        row = summary["YoY"].iloc[0]
        self.check_equal("summary: peril and status (warning YOY-RENAME)", (row["peril"], row["status"]),
                         ("Aviation", "WARNING"))
        self.check_close("summary: published STEC", row["N-1 published STEC"], self.stec(self.root / "out_2026"),
                         rel_tol=1e-12)
        effects = row["method effect"] + sum(row[f"step {step.id}"] for step in STEPS[1:])
        self.check_close("summary: effects add up to N", row["N-1 published STEC"] + effects, row["N STEC"],
                         rel_tol=1e-9)
        self.check_close("summary: N STEC", row["N STEC"], self.stec(self.with_yoy), rel_tol=1e-12)

    def test_run_without_previous_year(self):
        """[YOY-024] Run without previous year folder: unchanged

        Purpose: the year-on-year outputs appear only when a previous year folder is set; the
            outputs of a run without it are those of the tool before phase Y4.
        Source: docs/yoy.md section 6; decision of 2026-12-22 (a run with or without YoY gives
            the same N).
        Expected: without previous year: no yoy folder, no YoY sheet in result_report.xlsx and
            summary.xlsx, no YoY content in report.html; with it, the sheets Report and Data of
            result_report.xlsx and the sheets Perils and STEC of summary.xlsx hold the same values.
        """
        self.check_runs()
        self.check_true("no yoy folder", not (self.without / "Aviation" / YOY_DIR).exists())
        self.check_equal("result_report.xlsx sheets", load_workbook(self.without / "Aviation" /
                                                                    "result_report.xlsx").sheetnames, ["Report", "Data"])
        self.check_equal("summary.xlsx sheets", load_workbook(self.without / "summary.xlsx").sheetnames,
                         ["Perils", "STEC", "Issues"])
        data = report_data(self.without / "report.html")
        self.check_true("no YoY content in report.html", "yoy" not in data["perils"][0])
        for sheet in ("Report", "Data"):
            self.check_true(f"result_report.xlsx {sheet}: same values",
                            sheet_values(self.with_yoy / "Aviation" / "result_report.xlsx", sheet)
                            == sheet_values(self.without / "Aviation" / "result_report.xlsx", sheet))
        for sheet in ("Perils", "STEC"):
            a, b = (pd.read_excel(folder / "summary.xlsx", sheet_name=sheet) for folder in (self.with_yoy, self.without))
            self.check_true(f"summary.xlsx {sheet}: same values", a.equals(b))

    def test_performance(self):
        """[YOY-026] Performance: year-on-year time compared with the N run (measured, reported)

        Purpose: the cost of the year-on-year analysis is measured at each run and reported, so
            that its weight in the run is known (docs/yoy.md, cost).
        Source: docs/yoy.md (cost; benchmark of the sample folder, 19 perils, 1,000,000 years).
        Expected: the time of the analysis is in yoy.csv (per computed step), in summary.xlsx
            (per peril, > 0) and the sum of the step times does not exceed it; the wall times of
            the test runs with and without previous year are recorded (no threshold: the machine
            load varies; the benchmark is in docs/yoy.md).
        """
        self.check_runs()
        figures = pd.read_csv(self.with_yoy / "Aviation" / YOY_DIR / YOY_FILE, dtype={"step": str})
        steps = figures[(figures["column"] == TOTAL) & (figures["computed"] == "yes")]
        self.check_true("time per computed step", steps["seconds"].notna().all() and (steps["seconds"] >= 0).all())
        total = pd.read_excel(self.with_yoy / "summary.xlsx", sheet_name="YoY").iloc[0]["seconds"]
        self.check_true("time of the analysis in summary.xlsx", total > 0, total)
        self.check_true("steps within the analysis time", steps["seconds"].sum() <= total + 0.1,
                        f"{steps['seconds'].sum():.3f} s of steps, {total:.1f} s in all")
        self.check_true("run times recorded", math.isfinite(self.seconds_with) and math.isfinite(self.seconds_without),
                        f"with year-on-year {self.seconds_with:.1f} s, without {self.seconds_without:.1f} s "
                        f"(ratio {self.seconds_with / self.seconds_without:.2f})")


if __name__ == "__main__":
    unittest.main()
