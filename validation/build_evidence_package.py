"""Build the evidence package of the completed migration phases.

Runs the whole test suite once, then writes one folder per phase with everything needed
to show that the phase is migrated correctly:

    ../o_py_multiline_migration/evidence/<timestamp>/
        README.md                       verdict of every phase and contents of the package
        test_results_summary.docx       Word summary of the test results of every phase
        evidence_index.xlsx             verdict of every phase (sheet Phases) and of every test (sheet Tests)
        full_test_run/                  report of the whole run (report.md, results.csv,
                                        evidence.csv, environment.txt) + test catalogue
        phase_<N>_<name>/
            README.md                   scope, verdict, how to regenerate
            phase_<N>_test_results.docx Word summary of the test results of the phase
            phase_<N>_evidence.xlsx     sheets Summary, Tests, Evidence, R coverage, R bugs
                                        (+ Reference data for the phases that use frozen R results)
            distributions_<ts>/         phase 2 only: large R vs Python comparison
                                        (distributions_r_vs_python.xlsx and its inputs)

The phases, their tests and their R coverage come from tests/phases.py.

Usage:
    python3 validation/build_evidence_package.py                  all completed phases
    python3 validation/build_evidence_package.py --phases 1 2     only the given phases
    python3 validation/build_evidence_package.py --skip-r         reuse the latest R comparison instead of running R
"""

import argparse
import hashlib
import importlib
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

import paths  # noqa: E402  (tool and validation folders on sys.path)
REPO_DIR = paths.REPO_DIR

from openpyxl import Workbook, load_workbook  # noqa: E402
from openpyxl.styles import Alignment, Font, PatternFill  # noqa: E402
from openpyxl.utils import get_column_letter  # noqa: E402

import run_tests  # noqa: E402
from tests.evidence import EVIDENCE  # noqa: E402
from tests.phases import PHASES, R_FUNCTIONS  # noqa: E402

OUTPUT_ROOT = paths.OUTPUT_ROOT
EVIDENCE_ROOT = OUTPUT_ROOT / "evidence"
PARITY_ROOT = OUTPUT_ROOT / "parity"
R_BUGS = paths.DOCS_DIR / "r_bugs.md"
REFERENCE_DIR = paths.REFERENCE_DIR
DISTRIBUTIONS_PHASE = 2
CALIBRATION_PHASE = 3
SIMULATION_PHASE = 4
DOWNSIZING_PHASE = 5
REPORT_PHASE = 6
FINALISATION_PHASE = 7

TITLE_FONT = Font(bold=True, size=14, color="00008F")
HEADER_FONT = Font(bold=True, color="FFFFFF")
HEADER_FILL = PatternFill("solid", fgColor="00008F")
GREEN, RED, AMBER, GREY = "C6EFCE", "FFC7CE", "FFEB9C", "EDEDED"
STATUS_COLORS = {
    "PASS": GREEN, "PROVEN": GREEN, "True": GREEN, "Migrated": GREEN, "Fixed": GREEN, "Replaced": GREEN,
    "FAIL": RED, "ERROR": RED, "NOT RUN": RED, "NOT PROVEN": RED, "False": RED,
    "Dropped (dead code)": GREY, "Dropped (decision)": GREY,
}


# ------------------------------------------------------------------------------------ helpers

def slug(text):
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def status_color(value):
    text = str(value)
    if text in STATUS_COLORS:
        return STATUS_COLORS[text]
    return AMBER if text.startswith("Planned") else None


def write_table(sheet, start_row, headers, rows, color_columns=()):
    """Write a header row and data rows; colour the cells of the given columns by status."""
    for column, header in enumerate(headers, start=1):
        cell = sheet.cell(start_row, column, header)
        cell.font, cell.fill = HEADER_FONT, HEADER_FILL
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    for offset, row in enumerate(rows, start=1):
        for column, value in enumerate(row, start=1):
            if value is not None and not isinstance(value, (str, int, float, bool)):
                value = str(value)
            cell = sheet.cell(start_row + offset, column, value)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if headers[column - 1] in color_columns:
                color = status_color(value)
                if color:
                    cell.fill = PatternFill("solid", fgColor=color)
    return start_row + len(rows) + 2


def size_columns(sheet, widths=None):
    for column in range(1, sheet.max_column + 1):
        letter = get_column_letter(column)
        if widths and letter in widths:
            sheet.column_dimensions[letter].width = widths[letter]
            continue
        longest = max((len(str(sheet.cell(row, column).value or "")) for row in range(1, min(sheet.max_row, 300) + 1)),
                      default=8)
        sheet.column_dimensions[letter].width = min(max(10, longest + 2), 60)


def finish_list_sheet(sheet, widths=None):
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    size_columns(sheet, widths)


def markdown_tables(path):
    """[(heading, rows)] of every markdown table of a file: rows as lists of cleaned cells (header row
    included), heading = last '#' title above the table."""
    tables, current, heading = [], [], ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("|"):
            if not re.match(r"^\|[-| ]+\|$", line):
                current.append([re.sub(r"[`*]", "", cell).strip() for cell in line.strip("|").split("|")])
            continue
        if current:
            tables.append((heading, current))
            current = []
        if line.startswith("#"):
            heading = line.lstrip("#").strip()
    if current:
        tables.append((heading, current))
    return tables


# Section of validation/docs/r_bugs.md holding the other R defects found in each phase
DEFECT_SECTIONS = {DISTRIBUTIONS_PHASE: "Other defects", CALIBRATION_PHASE: "Other defects of the calibration",
                   SIMULATION_PHASE: "Other defects of the simulation",
                   DOWNSIZING_PHASE: "Other defects of the downsizing and outputs",
                   REPORT_PHASE: "Other defects of the Result Report"}


def r_bug_rows():
    """(header, documented bugs keyed by ID, defect header, {phase id: other defects}) from validation/docs/r_bugs.md."""
    tables = markdown_tables(R_BUGS)
    by_heading = {heading: rows for heading, rows in tables}
    bug_table = tables[0][1]
    defects = {phase: by_heading[heading][1:] for phase, heading in DEFECT_SECTIONS.items()}
    return bug_table[0], {row[0]: row for row in bug_table[1:]}, by_heading["Other defects"][0], defects


def reference_files(subfolder=None):
    folder = REFERENCE_DIR / subfolder if subfolder else REFERENCE_DIR
    return sorted(path for path in folder.rglob("*") if path.is_file())


# ------------------------------------------------------------------------------------ R comparison

# Large R vs Python comparisons run for a phase: (tool module, report pattern in PARITY_ROOT, unit)
COMPARISONS = {
    DISTRIBUTIONS_PHASE: ("compare_distributions_with_r", "distributions_*/distributions_r_vs_python.xlsx", "values"),
    CALIBRATION_PHASE: ("compare_calibration_with_r", "calibration_*/calibration_r_vs_python.xlsx", "fits"),
    SIMULATION_PHASE: ("compare_simulation_with_r", "simulation_*/simulation_r_vs_python.xlsx", "comparisons"),
    DOWNSIZING_PHASE: ("compare_downsizing_with_r", "downsizing_*/downsizing_r_vs_python.xlsx", "comparisons"),
    FINALISATION_PHASE: ("compare_end_to_end_with_r", "end_to_end_*/end_to_end_r_vs_python.xlsx", "comparisons"),
}


def latest_comparison(pattern):
    folders = sorted(PARITY_ROOT.glob(pattern))
    return folders[-1] if folders else None


def comparison_counts(path):
    """{status: count} and the number of Python values not equal to the exact value, read back from the Excel."""
    workbook = load_workbook(path, read_only=True)
    counts = {row[0]: int(row[1] or 0) for row in workbook["Status definitions"].iter_rows(min_row=2, values_only=True)
              if row[0]}
    python_checks = None
    for row in workbook["Summary"].iter_rows(values_only=True):
        if row and row[0] == "Python values not equal to the exact value":
            python_checks = int(row[1])
    workbook.close()
    return counts, python_checks


def r_comparison(phase, phase_dir, skip_r):
    """Run (or reuse) the large R vs Python comparison of a phase; returns (report, counts, checks, note)."""
    module_name, pattern, _ = COMPARISONS[phase["id"]]
    if not skip_r and shutil.which("Rscript"):
        comparison = importlib.import_module(module_name)
        print(f"\n=== Phase {phase['id']}: running the large R vs Python comparison ({phase['name']}) ===")
        path = comparison.run_comparison(output=phase_dir)[0]
        note = "run while building this package"
    else:
        source = latest_comparison(pattern)
        if source is None:
            return None, {}, None, f"no R comparison available: run tools/{module_name}.py"
        path = phase_dir / source.parent.name / source.name
        shutil.copytree(source.parent, path.parent)
        note = f"copied from {os.path.relpath(source.parent, REPO_DIR)} (R not run: {'--skip-r' if skip_r else 'Rscript not found'})"
    counts, python_checks = comparison_counts(path)
    return path, counts, python_checks, note


# ------------------------------------------------------------------------------------ phase workbook

def phase_rows(phase, infos, records):
    by_id = {info["id"]: info for info in infos}
    tests, checks = [], []
    for test_id in phase["tests"]:
        info = by_id.get(test_id)
        if info is None:
            tests.append([test_id, "(test not found)", "NOT RUN", "", "", "", "", "", ""])
            continue
        record = records.get(info["test"], {"status": "NOT RUN", "duration_s": "", "message": ""})
        recorded = EVIDENCE.get(info["test"], [])
        tests.append([test_id, info["title"], record["status"], len(recorded), record["duration_s"],
                      info["purpose"], info["source"], info["expected"], record["message"], info["test"]])
        for check in recorded:
            checks.append([test_id, check["quantity"], check["expected"], check["actual"], check["abs_diff"],
                           check["rel_diff"], check["tolerance"], str(check["passed"])])
    return tests, checks


def write_phase_workbook(path, phase, tests, checks, environment, extra):
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Summary"
    failed = [row[0] for row in tests if row[2] != "PASS"]
    coverage = phase["r_coverage"]
    status_counts = {}
    for row in coverage:
        status_counts[row[3]] = status_counts.get(row[3], 0) + 1

    summary["A1"] = f"Phase {phase['id']} - {phase['name']}: evidence of the migration"
    summary["A1"].font = TITLE_FONT
    items = [
        ("Verdict", extra["verdict"]),
        ("Scope", phase["scope"]),
        ("Tests", f"{len(tests)} tests: {len(tests) - len(failed)} PASS"
                  + (f", not passed: {', '.join(failed)}" if failed else "")),
        ("Recorded checks", f"{len(checks)} (sheet Evidence: expected, actual, deviation, tolerance)"),
        ("R coverage", ", ".join(f"{name} {count}" for name, count in status_counts.items())
                       + " (sheet R coverage)"),
        ("R bugs fixed in this phase", ", ".join(phase["bugs"]) or "none"),
        ("Python modules", "\n".join(phase["python"])),
        ("R tool", R_FUNCTIONS),
        *extra.get("summary_items", []),
        *environment,
        ("Regenerate", "python3 validation/build_evidence_package.py"),
    ]
    write_table(summary, 3, ["item", "value"], items, color_columns=("value",))
    summary["B4"].fill = PatternFill("solid", fgColor=GREEN if extra["verdict"] == "PROVEN" else RED)
    summary["B4"].font = Font(bold=True)
    size_columns(summary, {"A": 30, "B": 110})

    sheet = workbook.create_sheet("Tests")
    write_table(sheet, 1, ["ID", "Title", "Status", "Recorded checks", "Duration (s)", "Purpose", "Source",
                           "Expected", "Message", "Test"], tests, color_columns=("Status",))
    finish_list_sheet(sheet, {"B": 50, "F": 60, "G": 45, "H": 60, "I": 40, "J": 40})

    sheet = workbook.create_sheet("Evidence")
    write_table(sheet, 1, ["ID", "Quantity", "Expected", "Actual", "Absolute deviation", "Relative deviation",
                           "Tolerance", "Passed"], checks, color_columns=("Passed",))
    finish_list_sheet(sheet, {"B": 60, "C": 40, "D": 40})

    sheet = workbook.create_sheet("R coverage")
    write_table(sheet, 1, ["R file", "R element", "Python counterpart", "Status", "Comment", "Evidence tests"],
                coverage, color_columns=("Status",))
    finish_list_sheet(sheet, {"A": 30, "B": 55, "C": 50, "D": 22, "E": 50, "F": 35})

    sheet = workbook.create_sheet("R bugs")
    bug_header, bugs, defect_header, defects = r_bug_rows()
    sheet["A1"] = "Bugs of the R tool fixed in this phase (validation/docs/r_bugs.md)"
    sheet["A1"].font = Font(bold=True)
    bug_rows = [bugs[bug_id] for bug_id in phase["bugs"] if bug_id in bugs]
    next_row = write_table(sheet, 2, bug_header, bug_rows or [["none"] + [""] * (len(bug_header) - 1)])
    if phase["id"] in defects:
        sheet.cell(next_row, 1, f"Other defects of the R tool found in this phase ({phase['name'].lower()}; "
                                "validation/docs/r_bugs.md)").font = Font(bold=True)
        write_table(sheet, next_row + 1, defect_header, defects[phase["id"]])
    size_columns(sheet, {"A": 25, "B": 35, "C": 60, "D": 55, "E": 40})

    if extra.get("reference_files"):
        sheet = workbook.create_sheet("Reference data")
        rows = [[str(path.relative_to(REPO_DIR)), path.stat().st_size, sha256(path)] for path in extra["reference_files"]]
        write_table(sheet, 1, ["Frozen R result (tests/data/r_reference)", "Size (bytes)", "SHA-256"], rows)
        finish_list_sheet(sheet, {"A": 80, "C": 70})

    workbook.save(path)


def write_phase_readme(path, phase, tests, checks, extra):
    lines = [
        f"# Phase {phase['id']} - {phase['name']}",
        "",
        f"**Verdict: {extra['verdict']}**",
        "",
        phase["scope"],
        "",
        f"- Tests: {len(tests)} ({sum(row[2] == 'PASS' for row in tests)} PASS)",
        f"- Recorded checks: {len(checks)}",
        f"- R bugs fixed: {', '.join(phase['bugs']) or 'none'}",
        *(f"- {name}: {value}" for name, value in extra.get("summary_items", [])),
        "",
        "## Contents",
        "",
        f"- `phase_{phase['id']}_test_results.docx`: summary of the test results (Word)",
        f"- `phase_{phase['id']}_evidence.xlsx`: sheets Summary, Tests (purpose, source, expected, status of each "
        "test), Evidence (every recorded check), R coverage (each element of the R tool and its Python "
        "counterpart or the reason it is not migrated), R bugs"
        + (", Reference data (frozen R results with their SHA-256)" if extra.get("reference_files") else ""),
        *extra.get("readme_items", []),
        "",
        "Regenerate: `python3 validation/build_evidence_package.py`",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ------------------------------------------------------------------------------------ Word summary

DOCX_COLORS = {"PROVEN": GREEN, "NOT PROVEN": RED, "PASS": GREEN}


def _shade(cell, color):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    shading = OxmlElement("w:shd")
    shading.set(qn("w:val"), "clear")
    shading.set(qn("w:color"), "auto")
    shading.set(qn("w:fill"), color)
    cell._tc.get_or_add_tcPr().append(shading)


def _docx_table(document, headers, rows, widths=None, color_column=None):
    from docx.shared import Cm, Pt, RGBColor

    table = document.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    for cell, header in zip(table.rows[0].cells, headers):
        cell.text = ""
        run = cell.paragraphs[0].add_run(str(header))
        run.bold, run.font.size, run.font.color.rgb = True, Pt(8.5), RGBColor(0xFF, 0xFF, 0xFF)
        _shade(cell, "00008F")
    for row in rows:
        cells = table.add_row().cells
        for index, (cell, value) in enumerate(zip(cells, row)):
            cell.text = ""
            run = cell.paragraphs[0].add_run("" if value is None else str(value))
            run.font.size = Pt(8.5)
            if color_column is not None and index == color_column:
                color = DOCX_COLORS.get(str(value)) or (RED if str(value) in ("FAIL", "ERROR", "NOT RUN") else None)
                if color:
                    _shade(cell, color)
    if widths:
        table.autofit = False
        for row in table.rows:
            for cell, width in zip(row.cells, widths):
                cell.width = Cm(width)
    document.add_paragraph()
    return table


def write_summary_docx(path, title, results, counts, environment):
    """Word summary of the test results of the given phases (results: list of phase results)."""
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.shared import Cm, Pt, RGBColor

    document = Document()
    section = document.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = Cm(29.7), Cm(21.0)
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(section, side, Cm(1.8))
    document.styles["Normal"].font.name = "Calibri"
    document.styles["Normal"].font.size = Pt(10)

    heading = document.add_heading(title, level=0)
    for run in heading.runs:
        run.font.color.rgb = RGBColor(0x00, 0x00, 0x8F)
    proven = all(result["verdict"] == "PROVEN" for result in results)
    paragraph = document.add_paragraph()
    run = paragraph.add_run("Overall verdict: " + ("every phase is PROVEN" if proven else "at least one phase is NOT PROVEN"))
    run.bold = True
    run.font.color.rgb = RGBColor(0x00, 0x61, 0x00) if proven else RGBColor(0x9C, 0x00, 0x06)
    document.add_paragraph(
        "A phase is PROVEN when every test of the phase passes"
        " and, for the distributions, the calibration, the simulation, the downsizing and the end-to-end run,"
        " when the large comparison with the R"
        " tool has no unexplained difference (and, for the distributions, every Python value equals the exact"
        " value). The full detail of each test (purpose, source, expected result, every recorded check) is in"
        " the Excel workbook of the phase.")

    document.add_heading("Results by phase", level=1)
    _docx_table(document, ["Phase", "Name", "Verdict", "Tests", "PASS", "Recorded checks", "R bugs fixed"],
                [[r["phase"]["id"], r["phase"]["name"], r["verdict"], len(r["tests"]),
                  sum(row[2] == "PASS" for row in r["tests"]), len(r["checks"]), ", ".join(r["phase"]["bugs"]) or "-"]
                 for r in results], widths=[1.5, 5, 3, 2, 2, 3, 5], color_column=2)
    document.add_heading("Environment", level=1)
    _docx_table(document, ["Item", "Value"],
                [*environment, ("Whole test suite", ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))],
                widths=[5, 20])

    for result in results:
        phase = result["phase"]
        document.add_page_break()
        document.add_heading(f"Phase {phase['id']} - {phase['name']}: {result['verdict']}", level=1)
        document.add_paragraph(phase["scope"])
        for name, value in result["summary_items"]:
            paragraph = document.add_paragraph(style="List Bullet")
            paragraph.add_run(f"{name}: ").bold = True
            paragraph.add_run(str(value))
        document.add_heading("Tests", level=2)
        _docx_table(document, ["ID", "Title", "Status", "Checks", "Expected"],
                    [[row[0], row[1], row[2], row[3], row[7]] for row in result["tests"]],
                    widths=[2, 8, 1.8, 1.5, 12.7], color_column=2)
        document.add_heading("Coverage of the R tool", level=2)
        _docx_table(document, ["R file", "R element", "Python counterpart", "Status", "Evidence tests"],
                    [[row[0], row[1], row[2], row[3], row[5]] for row in phase["r_coverage"]],
                    widths=[4, 7, 7, 3, 5])
        _, bugs, _, defects = r_bug_rows()
        if phase["bugs"]:
            document.add_heading("R bugs fixed", level=2)
            _docx_table(document, ["ID", "R source", "Bug", "Impact on R results"],
                        [bugs[b][:4] for b in phase["bugs"] if b in bugs], widths=[2, 4, 10, 10])
        if defects.get(phase["id"]):
            document.add_heading("Other defects of the R tool", level=2)
            _docx_table(document, ["R source", "Defect", "Effect on the R results", "Python"],
                        defects[phase["id"]], widths=[4, 9, 7, 6])
    document.add_paragraph("Generated by validation/build_evidence_package.py.").runs[0].italic = True
    document.save(path)


# ------------------------------------------------------------------------------------ main

def environment_items(elapsed):
    commit, dirty = run_tests.git_state()
    import platform

    return [
        ("Date", f"{datetime.now():%Y-%m-%d %H:%M}"),
        ("Python", platform.python_version()),
        ("Packages", ", ".join(f"{name} {version}" for name, version in run_tests.package_versions().items())),
        ("Git commit", f"{commit} (uncommitted changes: {dirty})"),
        ("Test run duration", f"{elapsed:.1f} s for the whole suite"),
    ]


def build_package(phase_ids, skip_r, output_root=EVIDENCE_ROOT):
    package = Path(output_root) / f"{datetime.now():%Y%m%d_%H%M%S}"
    package.mkdir(parents=True)
    print(f"Evidence package: {package}\n\n=== Running the whole test suite ===")
    infos, records, elapsed, _ = run_tests.run_suite(verbosity=1)
    run_tests.write_catalogue(infos)
    full_run = package / "full_test_run"
    counts = run_tests.write_report(full_run, infos, records, elapsed)
    shutil.copy(run_tests.CATALOGUE_PATH, full_run / "test_catalogue.md")
    print("Whole suite: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    environment = environment_items(elapsed)

    index, results = [], []
    for phase in (p for p in PHASES if p["id"] in phase_ids):
        phase_dir = package / f"phase_{phase['id']}_{slug(phase['name'])}"
        phase_dir.mkdir()
        tests, checks = phase_rows(phase, infos, records)
        tests_ok = all(row[2] == "PASS" for row in tests)
        extra = {"summary_items": [], "readme_items": []}

        if phase["id"] == 0:
            extra["reference_files"] = reference_files()
        if phase["id"] == DISTRIBUTIONS_PHASE:
            extra["reference_files"] = reference_files("distributions")
        if phase["id"] == CALIBRATION_PHASE:
            extra["reference_files"] = reference_files("calibration")
        if phase["id"] == SIMULATION_PHASE:
            extra["reference_files"] = reference_files("simulation")
        if phase["id"] in COMPARISONS:
            unit = COMPARISONS[phase["id"]][2]
            path, status_counts, python_checks, note = r_comparison(phase, phase_dir, skip_r)
            if path is None:
                comparison_ok = False
                extra["summary_items"].append(("Large R vs Python comparison", note))
            else:
                unexplained = status_counts.get("UNEXPLAINED", 0)
                comparison_ok = unexplained == 0 and not python_checks
                total = sum(status_counts.values())
                details = ", ".join(f"{name} {count:,}" for name, count in status_counts.items() if count)
                exact = "" if python_checks is None else f", Python not equal to the exact value {python_checks}"
                extra["summary_items"] += [
                    ("Large R vs Python comparison", f"{total:,} {unit}, UNEXPLAINED {unexplained}{exact} ({note})"),
                    ("Comparison statuses", details),
                    ("Comparison report", str(path.relative_to(phase_dir))),
                ]
                extra["readme_items"].append(
                    f"- `{path.relative_to(phase_dir)}`: large R vs Python comparison ({total:,} {unit}, statuses "
                    "explained in its sheet Status definitions) and the inputs given to R")
            tests_ok = tests_ok and comparison_ok

        extra["verdict"] = "PROVEN" if tests_ok else "NOT PROVEN"
        workbook_path = phase_dir / f"phase_{phase['id']}_evidence.xlsx"
        write_phase_workbook(workbook_path, phase, tests, checks, environment, extra)
        write_phase_readme(phase_dir / "README.md", phase, tests, checks, extra)
        results.append({"phase": phase, "tests": tests, "checks": checks, "verdict": extra["verdict"],
                        "summary_items": extra["summary_items"]})
        write_summary_docx(phase_dir / f"phase_{phase['id']}_test_results.docx",
                           f"Phase {phase['id']} - {phase['name']}: test results", results[-1:], counts, environment)
        coverage = {}
        for row in phase["r_coverage"]:
            coverage[row[3]] = coverage.get(row[3], 0) + 1
        index.append([phase["id"], phase["name"], extra["verdict"], len(tests),
                      sum(row[2] == "PASS" for row in tests), len(checks),
                      ", ".join(f"{k} {v}" for k, v in coverage.items()), ", ".join(phase["bugs"]) or "-",
                      str(workbook_path.relative_to(package))])
        print(f"Phase {phase['id']} - {phase['name']}: {extra['verdict']} ({len(tests)} tests, {len(checks)} checks)")

    headers = ["Phase", "Name", "Verdict", "Tests", "PASS", "Recorded checks", "R coverage", "R bugs fixed",
               "Evidence workbook"]
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Phases"
    sheet["A1"] = "Multiline migration: evidence package"
    sheet["A1"].font = TITLE_FONT
    next_row = write_table(sheet, 3, headers, index, color_columns=("Verdict",))
    write_table(sheet, next_row, ["item", "value"],
                [("Whole test suite", ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))), *environment])
    size_columns(sheet, {"G": 45, "I": 50})
    sheet = workbook.create_sheet("Tests")
    write_table(sheet, 1, ["Phase", "ID", "Title", "Status", "Recorded checks", "Purpose", "Source", "Expected"],
                [[r["phase"]["id"], *row[:4], *row[5:8]] for r in results for row in r["tests"]],
                color_columns=("Status",))
    finish_list_sheet(sheet, {"C": 50, "F": 60, "G": 45, "H": 60})
    workbook.save(package / "evidence_index.xlsx")
    write_summary_docx(package / "test_results_summary.docx", "Multiline migration: test results", results,
                       counts, environment)

    lines = ["# Multiline migration: evidence package", "",
             *(f"- {name}: {value}" for name, value in environment),
             f"- Whole test suite: {', '.join(f'{k} {v}' for k, v in sorted(counts.items()))}", "",
             "| " + " | ".join(headers) + " |", "|" + "---|" * len(headers),
             *("| " + " | ".join(str(cell) for cell in row) + " |" for row in index), "",
             "- `test_results_summary.docx`: summary of the test results of every phase (Word)",
             "- `evidence_index.xlsx`: verdict of every phase (sheet Phases) and every test (sheet Tests)",
             "- `phase_<N>_<name>/`: evidence workbook, Word summary and README of each phase",
             "- `full_test_run/`: report of the whole test run and test catalogue", "",
             "Regenerate: `python3 validation/build_evidence_package.py`"]
    (package / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nEvidence package written: {package}")
    return package, all(row[2] == "PROVEN" for row in index)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--phases", type=int, nargs="+", default=[p["id"] for p in PHASES])
    parser.add_argument("--skip-r", action="store_true", help="reuse the latest R comparison instead of running R")
    parser.add_argument("--output", type=Path, default=EVIDENCE_ROOT)
    args = parser.parse_args()
    unknown = set(args.phases) - {p["id"] for p in PHASES}
    if unknown:
        sys.exit(f"Unknown phase(s): {sorted(unknown)}")
    _, proven = build_package(args.phases, args.skip_r, args.output)
    return 0 if proven else 1


if __name__ == "__main__":
    sys.exit(main())
