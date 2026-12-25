"""Tests of the decision helper (multiline.decision): python main.py <inputs> <outputs> decision-helper.

    DH-01  every two-parameter law goes through both scenarios on the test inputs (why the fitting
           error cannot choose, docs/decision_helper.md)
    DH-02  a decision helper run writes its outputs; the Lognormal is proposed for every scenario LoB
    DH-03  without Distributions_LoB.csv the decision helper runs (no current law), the model run
           still asks for the file (CHK-FILE-MISSING)
    DH-04  the proposed Distributions_LoB.csv is read by the model without any issue
    DH-05  the flags: the spread at RP 200 is (max - min) / min of the OEP of the three laws;
           DH-GPD-HEAVY and DH-GPD-BOUNDED on scenarios built for them; share of the events beyond each
           scenario loss (Poisson: 1 / N = -ln(1 - 1 / RP) / frequency); DH-PML-REACHED also on the
           current law (a GPD reaching the PML before RP 200 while the proposed Lognormal does not)
    DH-06  mean event loss capped at the PML: exact mean when the PML is out of reach
    DH-07  an unknown law in Distributions_LoB.csv is a warning (DH-CURRENT-LAW), not an error
    DH-08  the run report page is unchanged by the split of its script (common.js + report.js)

Run from the tool folder:
    python -m unittest discover tests -v
"""

import csv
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

from multiline.common.issues import IssueLog  # noqa: E402
from multiline.common.layout import (CHECKS_FILE, DECISION_EXCEL_FILE, DECISION_LAWS_TABLE,  # noqa: E402
                                     DECISION_LOBS_TABLE, DECISION_REPORT_FILE, DISTRIBUTIONS_FILE,
                                     PROPOSED_INPUTS_DIR, table_path)
from multiline.common.model import LobInputs, Scenario, SeverityLaw  # noqa: E402
from multiline.decision.analysis import (COMPARED_LAWS, DEFAULT_LAW, KEY_RETURN_PERIOD, RETURN_PERIODS,  # noqa: E402
                                         advise_lob, advise_peril, capped_mean)
from multiline.frequency.laws import peril_frequency, thin  # noqa: E402
from multiline.inputs.reading import (RawPeril, find_peril_dirs,  # noqa: E402
                                      load_perils, read_distributions, read_parameters,
                                      read_run_settings)
from multiline.reporting.html import ASSETS_DIR, template  # noqa: E402
from multiline.run.orchestration import DECISION_HELPER, run  # noqa: E402
from multiline.severity.laws import GeneralizedPareto, Lognormal, Weibull  # noqa: E402

DATA_DIR = TOOL_DIR.parent / "templates" / "example_inputs" / "current"    # the example of the templates


def load(inputs, default_law=DEFAULT_LAW):
    log = IssueLog()
    workbook = read_parameters(inputs, log)
    settings = read_run_settings(inputs, log, workbook)
    return load_perils(inputs, find_peril_dirs(inputs), settings, workbook, log, default_law=default_law)


def read_rows(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


class DecisionHelperRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = Path(tempfile.mkdtemp())
        cls.inputs = cls.work / "inputs"
        shutil.copytree(DATA_DIR, cls.inputs)
        cls.output = cls.work / "decision"
        with redirect_stderr(io.StringIO()):
            cls.code = run(cls.inputs, run_dir=cls.output, mode=DECISION_HELPER)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work)

    def test_dh01_three_laws_reproduce_the_scenarios(self):
        perils = load(self.inputs)
        count = 0
        for name, (peril, log) in perils.items():
            advice = advise_peril(peril, IssueLog())
            for lob in advice.lobs.values():
                if lob.custom:
                    continue
                count += 1
                for law in COMPARED_LAWS:
                    self.assertTrue(lob.laws[law].reproduces, f"{name}/{lob.name} {law.value}")
        self.assertGreater(count, 0)

    def test_dh02_outputs(self):
        self.assertEqual(self.code, 0)
        for name in (DECISION_REPORT_FILE, DECISION_EXCEL_FILE, CHECKS_FILE):
            self.assertTrue((self.output / name).is_file(), name)
        lobs = read_rows(table_path(self.output, DECISION_LOBS_TABLE))
        laws = read_rows(table_path(self.output, DECISION_LAWS_TABLE))
        scenario_lobs = [row for row in lobs if row["type"] == "scenarios"]
        self.assertTrue(scenario_lobs)
        self.assertTrue(all(row["proposed_law"] == DEFAULT_LAW.value for row in scenario_lobs))
        self.assertEqual(len(laws), 4 * len(scenario_lobs))      # four fitted laws per scenario LoB
        proposed = sorted((self.output / PROPOSED_INPUTS_DIR).rglob(DISTRIBUTIONS_FILE))
        self.assertEqual(len(proposed), len({row["peril"] for row in scenario_lobs}))
        for path in proposed:
            for row in read_rows(path):
                self.assertEqual(row["Distribution"], DEFAULT_LAW.value)
        page = (self.output / DECISION_REPORT_FILE).read_text(encoding="utf-8")
        self.assertIn("function lineChart", page)         # common.js inlined
        self.assertIn("function lobCard", page)           # decision_helper.js inlined

    def test_dh03_without_distributions_file(self):
        work = Path(tempfile.mkdtemp())
        try:
            inputs = work / "inputs"
            shutil.copytree(DATA_DIR, inputs)
            removed = sorted(inputs.rglob(DISTRIBUTIONS_FILE))[0]
            removed.unlink()
            name = removed.parent.relative_to(inputs).as_posix()
            peril, log = load(inputs)[name]
            self.assertIsNotNone(peril)
            self.assertIsNone(peril.current_laws)
            self.assertFalse(log.has_errors)
            perils = load(inputs, default_law=None)     # model run (no default law): the file is required
            self.assertIn("CHK-FILE-MISSING", perils[name][1].codes("ERROR"))
            with redirect_stderr(io.StringIO()):
                self.assertEqual(run(inputs, run_dir=work / "out", mode=DECISION_HELPER), 0)
        finally:
            shutil.rmtree(work)

    def test_dh04_proposed_file_read_by_the_model(self):
        for path in (self.output / PROPOSED_INPUTS_DIR).rglob(DISTRIBUTIONS_FILE):
            raw = RawPeril(name="p", folder=path.parent, scenarios={})
            log = IssueLog()
            read_distributions(raw, log)
            self.assertFalse(log.issues, path)
            self.assertTrue(raw.laws)

    def test_dh07_unknown_current_law_is_a_warning(self):
        work = Path(tempfile.mkdtemp())
        try:
            inputs = work / "inputs"
            shutil.copytree(DATA_DIR, inputs)
            path = sorted(inputs.rglob(DISTRIBUTIONS_FILE))[0]
            lines = path.read_text(encoding="utf-8").splitlines()
            separator = ";" if ";" in lines[0] else ","        # the CSV format is detected by the tool
            lob = lines[1].split(separator)[0]
            lines[1] = f"{lob}{separator}Gamma"
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            name = path.parent.relative_to(inputs).as_posix()
            peril, log = load(inputs)[name]
            self.assertIsNotNone(peril)
            self.assertIn("DH-CURRENT-LAW", log.codes("WARNING"))
            self.assertIsNone(peril.current_laws[lob])
        finally:
            shutil.rmtree(work)


class DecisionHelperFlags(unittest.TestCase):
    FREQUENCY = thin(peril_frequency(1.0, 1.0), 0.0)

    def advise(self, scenario):
        log = IssueLog()
        lob = LobInputs("LoB", 0.0, DEFAULT_LAW, scenario=scenario)
        return advise_lob(lob, self.FREQUENCY, None, log), log

    def test_dh05_spread_and_flags(self):
        advice, _ = self.advise(Scenario(1e5, 10, 1e6, 50, 5e6, 1e9))
        index = RETURN_PERIODS.index(KEY_RETURN_PERIOD)
        values = [advice.laws[law].oep[index] for law in COMPARED_LAWS]
        self.assertAlmostEqual(advice.spread_key, max(values) / min(values) - 1, places=12)
        self.assertEqual(advice.proposed_law, DEFAULT_LAW)
        for n, rp in zip(advice.events_per_exceedance, (10, 50)):    # Poisson, 1 event a year
            self.assertAlmostEqual(n, 1 / -math.log(1 - 1 / rp), places=9)

        heavy, log = self.advise(Scenario(1e5, 10, 1e6, 100, 1e8, 1e12))
        self.assertGreaterEqual(heavy.laws[SeverityLaw.GPD].shape, 1)
        self.assertIn("DH-GPD-HEAVY", log.codes("WARNING"))

        bounded, log = self.advise(Scenario(1e5, 10, 1e6, 100, 1.5e6, 1e8))
        self.assertLess(bounded.laws[SeverityLaw.GPD].shape, 0)
        self.assertIn("DH-GPD-BOUNDED", log.codes("WARNING"))

    def test_dh05_pml_reached_by_the_current_law(self):
        scenario = Scenario(5.2e6, 10, 41e6, 40, 170e6, 640e6)       # sample folder, Mexico liability
        frequency = thin(peril_frequency(0.35, 0.35), 0.1)
        lob = LobInputs("LoB", 0.1, DEFAULT_LAW, scenario=scenario)
        log = IssueLog()
        advice = advise_lob(lob, frequency, None, log)
        self.assertGreater(advice.laws[DEFAULT_LAW].pml_return_period, KEY_RETURN_PERIOD)
        self.assertNotIn("DH-PML-REACHED", log.codes())
        log = IssueLog()
        advice = advise_lob(lob, frequency, SeverityLaw.GPD, log)
        self.assertLessEqual(advice.laws[SeverityLaw.GPD].pml_return_period, KEY_RETURN_PERIOD)
        self.assertIn("DH-PML-REACHED", log.codes("WARNING"))
        self.assertIn("(current)", next(i.message for i in log.issues if i.code == "DH-PML-REACHED"))

    def test_dh06_capped_mean(self):
        for law in (Lognormal(1e5, 13, 1.5), Weibull(1e5, 0.7, 1e6), GeneralizedPareto(1e5, 0.3, 1e6),
                    GeneralizedPareto(1e5, -0.2, 1e6)):
            self.assertAlmostEqual(capped_mean(law, 1e5, 1e18) / law.mean(), 1.0, places=9)
            self.assertLess(capped_mean(law, 1e5, 5e6), law.mean() + 1e-6)

    def test_dh08_run_report_page(self):
        def asset(name):
            return (ASSETS_DIR / name).read_text(encoding="utf-8")
        expected = (asset("report.html").replace("__STYLE__", asset("report.css"))
                    .replace("__SCRIPT__", asset("common.js") + asset("report.js")))
        self.assertEqual(template(), expected)
        self.assertNotIn("function lobCard", template())


if __name__ == "__main__":
    unittest.main()
