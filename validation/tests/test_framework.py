"""Tests of the test framework itself: documentation and evidence recording."""

import unittest
from pathlib import Path

from tests.evidence import EVIDENCE, TestDocError, TraceableTestCase, parse_test_doc

TESTS_DIR = Path(__file__).resolve().parent


def all_test_methods():
    suite = unittest.TestLoader().discover(str(TESTS_DIR), top_level_dir=str(TESTS_DIR.parent))
    stack = [suite]
    while stack:
        item = stack.pop()
        if isinstance(item, unittest.TestSuite):
            stack.extend(item)
        else:
            yield item


class TestDocumentation(TraceableTestCase):
    def test_every_test_is_documented_with_a_unique_id(self):
        """[TST-001] Every test is documented with a unique identifier

        Purpose: guarantee the traceability of the migration evidence: each test states
            its purpose, its source and its expected result.
        Source: migration requirement (test catalogue for the migration document).
        Expected: every test docstring parses (header + Purpose/Source/Expected) and no
            identifier is used twice.
        """
        errors, owners = [], {}
        for test in all_test_methods():
            if isinstance(test, unittest.loader._FailedTest):
                errors.append(f"{test.id()}: module failed to import")
                continue
            method = getattr(test, test._testMethodName)
            try:
                info = parse_test_doc(method.__doc__)
            except TestDocError as error:
                errors.append(f"{test.id()}: {error}")
                continue
            owners.setdefault(info["id"], []).append(test.id())
        duplicates = {test_id: tests for test_id, tests in owners.items() if len(tests) > 1}
        self.check_equal("tests with an invalid docstring", errors, [])
        self.check_equal("identifiers used more than once", duplicates, {})
        self.check_true("number of documented tests > 0", len(owners) > 0, f"{len(owners)} tests")

    def test_parser_rejects_incomplete_docstrings(self):
        """[TST-002] The docstring parser rejects incomplete documentation

        Purpose: make sure an undocumented or partially documented test cannot slip in.
        Source: format defined in tests/evidence.py.
        Expected: missing docstring, bad header or missing field raise TestDocError;
            a complete docstring (with multi-line fields) is parsed field by field.
        """
        invalid = {
            "no docstring": None,
            "bad header": "FRQ-001 title\nPurpose: p\nSource: s\nExpected: e",
            "missing Source": "[FRQ-001] title\nPurpose: p\nExpected: e",
        }
        for label, docstring in invalid.items():
            with self.assertRaises(TestDocError, msg=label):
                parse_test_doc(docstring)
            self.check_true(f"rejected: {label}", True)

        info = parse_test_doc("[FRQ-001] A title\n\nPurpose: line one\n    line two\nSource: s\nExpected: e")
        self.check_equal("parsed id", info["id"], "FRQ-001")
        self.check_equal("parsed multi-line purpose", info["purpose"], "line one line two")


def expand_test_references(text):
    """'CHK-009..CHK-011, BUG-001' -> ['CHK-009', 'CHK-010', 'CHK-011', 'BUG-001']; '-' -> []."""
    ids = []
    for part in (p.strip() for p in text.split(",")):
        if part in ("", "-"):
            continue
        if ".." in part:
            first, last = part.split("..")
            prefix = first.split("-")[0]
            ids.extend(f"{prefix}-{n:03d}" for n in range(int(first.split("-")[1]), int(last.split("-")[1]) + 1))
        else:
            ids.append(part)
    return ids


class TestPhases(TraceableTestCase):
    def test_every_test_belongs_to_one_phase(self):
        """[TST-004] Every test belongs to exactly one migration phase

        Purpose: the evidence package of each phase must list all the tests that prove it;
            a test left out of every phase, listed twice, or a phase citing a test that does
            not exist would make the package incomplete or wrong.
        Source: tests/phases.py (phase table used by validation/build_evidence_package.py).
        Expected: the tests of the phases are exactly the documented tests, each one in a
            single phase; every test cited in an R coverage row exists (ranges expanded,
            ignoring the numbers that were never used).
        """
        from tests.phases import PHASES

        documented = set()
        for test in all_test_methods():
            method = getattr(test, test._testMethodName, None)
            try:
                documented.add(parse_test_doc(method.__doc__)["id"])
            except (TestDocError, TypeError):
                pass
        listed = [test_id for phase in PHASES for test_id in phase["tests"]]
        twice = sorted({test_id for test_id in listed if listed.count(test_id) > 1})
        self.check_equal("tests listed in more than one phase", twice, [])
        self.check_equal("documented tests in no phase", sorted(documented - set(listed)), [])
        self.check_equal("phase tests that do not exist", sorted(set(listed) - documented), [])

        cited = {test_id for phase in PHASES for row in phase["r_coverage"] for test_id in expand_test_references(row[5])}
        never_used = {"INP-011", "CHK-016"}
        self.check_equal("R coverage rows citing unknown tests", sorted(cited - documented - never_used), [])
        uncovered = [f"phase {phase['id']}: {row[1]}" for phase in PHASES for row in phase["r_coverage"]
                     if row[3] in ("Migrated", "Fixed", "Replaced") and not expand_test_references(row[5])]
        self.check_equal("migrated R elements without evidence test", uncovered, [])
        self.check_true("phases defined", len(PHASES) > 0, f"{len(PHASES)} phases, {len(listed)} tests")


class TestEvidenceRecording(TraceableTestCase):
    def test_check_close_records_and_enforces_tolerance(self):
        """[TST-003] Numerical checks are recorded and enforce their tolerance

        Purpose: the evidence file must contain the expected value, the actual value, the
            deviation and the tolerance of every numerical check, and a check outside its
            tolerance must fail.
        Source: tests/evidence.py (TraceableTestCase.check_close).
        Expected: a check within tolerance records passed=True with its deviation; a check
            outside tolerance raises AssertionError and records passed=False.
        """
        probe = TraceableTestCase("run")
        probe.setUp()
        probe.check_close("within tolerance", 100.5, 100.0, rel_tol=0.01)
        with self.assertRaises(AssertionError):
            probe.check_close("outside tolerance", 102.0, 100.0, rel_tol=0.01)
        within, outside = EVIDENCE.pop(probe.id())

        self.check_equal("within: passed", within["passed"], True)
        self.check_close("within: recorded abs deviation", within["abs_diff"], 0.5, abs_tol=1e-12)
        self.check_equal("within: recorded tolerance", within["tolerance"], "rel 0.01")
        self.check_equal("outside: passed", outside["passed"], False)
        self.check_close("outside: recorded rel deviation", outside["rel_diff"], 0.02, abs_tol=1e-12)


if __name__ == "__main__":
    unittest.main()
