"""Non-regression test of the tool: a small previous year / N run gives the frozen results.

The inputs are the example of templates/example_inputs (previous and current: 4 perils of 4 entities,
scenario and custom LoBs, every kind of year-on-year change, a renamed LoB), with smaller run settings
(REGRESSION_SETTINGS: 100,000 simulated years, about 10 s). They are run as an entity runs them: the
previous year, then N with the previous year inputs and outputs (year-on-year analysis, published figures
read in the previous year catfiles). Each output CSV file is summarised by a fingerprint (per numeric
column: count, sum, min and max; per text column: a hash of its values; the tables of details/ peril by
peril) and compared with
tests/data/expected_fingerprints.csv; numbers within a relative 1e-9 (other processors or libraries
may change the last digits), text exactly. The issue codes of each peril are compared too.

Run from the tool folder:
    python -m unittest discover tests -v
After a change of the results that is intended (and explained), freeze the new results with:
    python tests/test_regression.py --update
"""

import csv
import hashlib
import io
import math
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

TOOL_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOL_DIR))

from multiline.common.layout import PARAMETERS_FILE  # noqa: E402
from multiline.inputs.parameters import build_parameters_workbook, read_parameters_values  # noqa: E402
from multiline.run.orchestration import run  # noqa: E402

EXAMPLE_DIR = TOOL_DIR.parent / "templates" / "example_inputs"    # inputs of the test
EXPECTED_FILE = Path(__file__).resolve().parent / "data" / "expected_fingerprints.csv"
YEARS = ("previous", "current")
OUTPUTS = {year: f"outputs_{year}" for year in YEARS}
# Run sheet of the example replaced by these settings (the Perils sheet is kept as it is).
# The example runs 1,000,000 years; the test runs 100,000 to stay fast. The N run reads the
# previous year outputs in ../outputs_previous (published figures, step 0a of the year-on-year).
REGRESSION_SETTINGS = {
    "previous": {"run_name": "regression_previous", "simulated_years": 100_000, "catfile_years": 10_000,
                 "full_size_catfile": "No"},
    "current": {"run_name": "regression_current", "simulated_years": 100_000, "catfile_years": 10_000,
                "full_size_catfile": "No", "previous_year_inputs": "../previous",
                "previous_year_outputs": f"../{OUTPUTS['previous']}"},
}
SKIPPED_COLUMNS = {"seconds"}                           # run times (yoy.csv)
ISSUE_COLUMNS = ("peril", "severity", "code")           # input_checks.csv: messages may hold paths
REL_TOL = 1e-9
HEADER = ["file", "column", "statistic", "value"]


def run_case(work):
    """Run the previous year then N in work (a copy of the example with REGRESSION_SETTINGS).

    Returns ({year: exit code}, console messages of the runs)."""
    codes, console = {}, io.StringIO()
    for year in YEARS:
        shutil.copytree(EXAMPLE_DIR / year, work / year)
        workbook = work / year / PARAMETERS_FILE
        _, perils = read_parameters_values(workbook)
        build_parameters_workbook(workbook, REGRESSION_SETTINGS[year], perils)
    with redirect_stderr(console):
        for year in YEARS:
            codes[year] = run(work / year, run_dir=work / OUTPUTS[year], workers=1)
    return codes, console.getvalue()


def _number(text):
    try:
        value = float(text)
    except ValueError:
        return None
    return value


def _normalise(text, work):
    """Cell text without the temporary folder of the run (paths in a few notes)."""
    for root in sorted({str(work), str(work.resolve())}, key=len, reverse=True):   # /private/var before /var
        if root in text:
            text = text.replace(root, "<work>").replace("\\", "/")
    return text


def fingerprint_rows(path, relative, work):
    """Fingerprint rows (file, column, statistic, value) of one output CSV file; a table of details/
    (columns entity and peril first) gets one fingerprint per peril, file named <file>#<peril>."""
    with open(path, newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    header, body = rows[0], rows[1:]
    if header[:2] == ["entity", "peril"]:
        perils = {}
        for row in body:
            perils.setdefault(row[1], []).append(row)
        return [out for peril, peril_body in perils.items()
                for out in body_fingerprint(header, peril_body, f"{relative}#{peril}", work)]
    return body_fingerprint(header, body, relative, work)


def body_fingerprint(header, body, relative, work):
    """Fingerprint rows of the rows body of a CSV file (header: its column names)."""
    columns = ISSUE_COLUMNS if relative.endswith("input_checks.csv") else header
    out = [(relative, "", "rows", len(body))]
    for name in columns:
        if name in SKIPPED_COLUMNS:
            continue
        index = header.index(name)
        cells = [_normalise(row[index], work) if index < len(row) else "" for row in body]
        numbers = [_number(cell) for cell in cells if cell not in ("", "NA")]
        if body and numbers and all(value is not None for value in numbers):
            finite = [value for value in numbers if math.isfinite(value)]
            out += [(relative, name, "count", len(finite)), (relative, name, "non-finite", len(numbers) - len(finite)),
                    (relative, name, "sum", math.fsum(finite)),
                    (relative, name, "min", min(finite) if finite else ""),
                    (relative, name, "max", max(finite) if finite else "")]
        else:
            text = "\n".join(sorted(cells)) if relative.endswith("input_checks.csv") else "\n".join(cells)
            out.append((relative, name, "text", hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]))
    return out


def fingerprints(work):
    """Fingerprint rows of every output CSV file of both runs (inputs snapshots left out)."""
    rows = []
    for year in YEARS:
        output = work / OUTPUTS[year]
        for path in sorted(output.rglob("*.csv"), key=lambda p: p.relative_to(output).as_posix()):
            relative = path.relative_to(output)
            if relative.parts[0] == "inputs_snapshot":
                continue
            rows += fingerprint_rows(path, f"{year}/{relative.as_posix()}", work)
    return [tuple(str(value) for value in row) for row in rows]


def read_expected():
    with open(EXPECTED_FILE, newline="", encoding="utf-8") as handle:
        return [tuple(row) for row in list(csv.reader(handle))[1:]]


def write_expected():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        codes, console = run_case(work)
        if any(codes.values()):
            raise SystemExit(f"the runs failed ({codes}): nothing frozen\n{console}")
        rows = fingerprints(work)
    with open(EXPECTED_FILE, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(HEADER)
        writer.writerows(rows)
    print(f"{len(rows)} fingerprint rows written to {EXPECTED_FILE}")


def same_value(expected, actual):
    a, b = _number(expected), _number(actual)
    if a is None or b is None:
        return expected == actual
    if math.isnan(a) or math.isnan(b):
        return math.isnan(a) and math.isnan(b)
    return math.isclose(a, b, rel_tol=REL_TOL, abs_tol=1e-6)


class RegressionTest(unittest.TestCase):
    def test_results_unchanged(self):
        """A previous year and an N run with year-on-year analysis give the frozen results."""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            codes, console = run_case(work)
            actual = fingerprints(work)
        self.assertEqual(codes, {year: 0 for year in YEARS},
                         "exit codes; end of the run messages:\n" + "\n".join(console.splitlines()[-30:]))
        expected = {row[:3]: row[3] for row in read_expected()}
        found = {row[:3]: row[3] for row in actual}
        missing = sorted({key[0] for key in expected} - {key[0] for key in found})
        extra = sorted({key[0] for key in found} - {key[0] for key in expected})
        self.assertEqual((missing, extra), ([], []), "output files missing / not expected")
        differences = [f"{'/'.join(key)}: expected {expected[key]}, got {found.get(key)}"
                       for key in expected if key not in found or not same_value(expected[key], found[key])]
        differences += [f"{'/'.join(key)}: not expected" for key in found if key not in expected]
        self.assertEqual(differences, [], f"{len(differences)} difference(s), first ones:\n"
                         + "\n".join(differences[:20]))


if __name__ == "__main__":
    if "--update" in sys.argv:
        write_expected()
    else:
        unittest.main()
