"""Traceable tests: documented test cases that record numerical evidence.

Every test method must start its docstring with a header and three fields:

    [FRQ-003] NegBin thinning matches R

    Purpose: what the test demonstrates.
    Source: where the expected value comes from (R reference file, formula,
        technical documentation section, R bug number...).
    Expected: the expected result and its tolerance.

Checks made with the check_* methods are stored as evidence (quantity, expected,
actual, deviation, tolerance, pass/fail). validation/run_tests.py writes them to a
timestamped test report; plain "python -m unittest" still runs every test.
"""

import math
import os
import re
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

TEST_ID_PATTERN = re.compile(r"^\[(?P<id>[A-Z][A-Z0-9]{2}-\d{3})\]\s+(?P<title>\S.*)$")
DOC_FIELDS = ("Purpose", "Source", "Expected")

# test id (unittest id, e.g. "tests.test_x.Class.test_y") -> list of evidence rows
EVIDENCE = defaultdict(list)


def _local_prefixes():
    """Folders of this machine that must not appear in the stored evidence, longest first."""
    repo = Path(__file__).resolve().parents[2]
    temp = Path(tempfile.gettempdir())
    prefixes = {
        str(temp): "<tmp>", os.path.realpath(temp): "<tmp>",
        str(repo): "<repo>", str(repo.parent): "<work>",
        str(Path.home()): "~",
    }
    return sorted(prefixes.items(), key=lambda item: len(item[0]), reverse=True)


LOCAL_PREFIXES = _local_prefixes()


def portable(value):
    """Value to store as evidence: local folders (temporary, repository, home) replaced by
    <tmp>, <repo>, <work> or ~, so the evidence does not depend on the machine."""
    if isinstance(value, Path):
        value = str(value)
    if isinstance(value, str):
        for prefix, name in LOCAL_PREFIXES:
            value = value.replace(prefix, name)
        return value
    if isinstance(value, (list, tuple)) and any(isinstance(item, (str, Path)) for item in value):
        return type(value)(portable(item) for item in value) if isinstance(value, list) else \
            tuple(portable(item) for item in value)
    return value


class TestDocError(ValueError):
    """Raised when a test docstring does not follow the required format."""


def parse_test_doc(docstring):
    """Parse a test docstring into {id, title, purpose, source, expected}."""
    if not docstring or not docstring.strip():
        raise TestDocError("missing docstring")
    lines = [line.strip() for line in docstring.strip().splitlines()]
    header = TEST_ID_PATTERN.match(lines[0])
    if header is None:
        raise TestDocError(f"first line must look like '[ABC-001] Title', got: {lines[0]!r}")

    fields = {}
    current = None
    for line in lines[1:]:
        field_match = re.match(rf"^({'|'.join(DOC_FIELDS)}):\s*(.*)$", line)
        if field_match:
            current = field_match.group(1)
            fields[current] = field_match.group(2)
        elif current and line:
            fields[current] = f"{fields[current]} {line}".strip()

    missing = [name for name in DOC_FIELDS if not fields.get(name)]
    if missing:
        raise TestDocError(f"missing field(s): {', '.join(missing)}")
    return {
        "id": header.group("id"),
        "title": header.group("title"),
        "purpose": fields["Purpose"],
        "source": fields["Source"],
        "expected": fields["Expected"],
    }


def _format_tolerance(rel_tol, abs_tol):
    parts = []
    if rel_tol:
        parts.append(f"rel {rel_tol:g}")
    if abs_tol:
        parts.append(f"abs {abs_tol:g}")
    return " / ".join(parts) or "exact"


class TraceableTestCase(unittest.TestCase):
    """unittest.TestCase whose checks are recorded as evidence."""

    def setUp(self):
        super().setUp()
        EVIDENCE.pop(self.id(), None)

    def _record(self, quantity, expected, actual, tolerance, passed, abs_diff=None, rel_diff=None):
        EVIDENCE[self.id()].append(
            {
                "quantity": portable(quantity),
                "expected": portable(expected),
                "actual": portable(actual),
                "abs_diff": abs_diff,
                "rel_diff": rel_diff,
                "tolerance": tolerance,
                "passed": passed,
            }
        )

    def check_close(self, quantity, actual, expected, rel_tol=0.0, abs_tol=0.0):
        """Check |actual - expected| <= max(rel_tol * |expected|, abs_tol) and record it."""
        actual, expected = float(actual), float(expected)
        abs_diff = abs(actual - expected)
        rel_diff = abs_diff / abs(expected) if expected != 0 else (0.0 if abs_diff == 0 else math.inf)
        passed = abs_diff <= max(rel_tol * abs(expected), abs_tol)
        self._record(quantity, expected, actual, _format_tolerance(rel_tol, abs_tol), passed, abs_diff, rel_diff)
        if not passed:
            self.fail(
                f"{quantity}: actual {actual!r} vs expected {expected!r} "
                f"(abs diff {abs_diff:.3g}, rel diff {rel_diff:.3g}, tolerance {_format_tolerance(rel_tol, abs_tol)})"
            )

    def check_equal(self, quantity, actual, expected):
        """Check actual == expected and record it."""
        passed = actual == expected
        self._record(quantity, expected, actual, "exact", passed)
        if not passed:
            self.fail(f"{quantity}: actual {actual!r} vs expected {expected!r}")

    def check_true(self, quantity, condition, detail=""):
        """Check a boolean condition and record it (detail is stored as the actual value)."""
        passed = bool(condition)
        self._record(quantity, True, detail or passed, "condition", passed)
        if not passed:
            self.fail(f"{quantity}: condition not met {detail}".strip())
