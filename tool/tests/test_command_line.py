"""Tests of the command line: python main.py <inputs> <outputs> <type>.

    CLI-01  the three arguments are read: input folder, output folder (made absolute), type of run
    CLI-02  a missing argument (no output folder) or an unknown type of run stops with the usage
    CLI-03  the types of run of main.py are the modes of multiline.run.orchestration (main.py does not
            import the package before checking the Python version and the packages)
    CLI-04  run folder: <outputs>/<run name>_<date>_<time> (calibration) and
            <outputs>/<run name>_decision_helper_<date>_<time> (decision helper); an exact run
            folder (run_dir, used by the tests) wins; run() without output folder is refused
    CLI-05  a run creates its dated run folder inside the output folder of the command (decision
            helper on the test inputs: no simulation)
    CLI-06  a parameters.xlsx of an earlier version, with an "Output folder" row in the Run sheet,
            is still read: the row is ignored (the output folder is given in the command)

Run from the tool folder:
    python -m unittest discover tests -v
"""

import io
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from datetime import datetime
from pathlib import Path

from openpyxl import load_workbook

TOOL_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOL_DIR))

import main  # noqa: E402
from multiline.common.issues import IssueLog  # noqa: E402
from multiline.common.layout import DECISION_REPORT_FILE, DECISION_RUN_SUFFIX  # noqa: E402
from multiline.common.model import RunSettings  # noqa: E402
from multiline.inputs.parameters import PARAMETERS_FILE, RUN_SHEET  # noqa: E402
from multiline.inputs.reading import read_parameters, read_run_settings  # noqa: E402
from multiline.run.orchestration import (CALIBRATION, DECISION_HELPER, MODES, resolve_output_dir,  # noqa: E402
                                         run, run_folder)

DATA_DIR = Path(__file__).resolve().parent / "data" / "current"


class CommandLine(unittest.TestCase):
    def test_cli01_three_arguments(self):
        options = main.parse_arguments(["some/inputs", "some/outputs", "decision-helper"])
        self.assertEqual(options.inputs, Path("some/inputs").resolve())
        self.assertEqual(options.outputs, Path("some/outputs").resolve())
        self.assertTrue(options.outputs.is_absolute())
        self.assertEqual(options.type, "decision-helper")
        self.assertEqual(main.parse_arguments(["in", "out", "calibration"]).type, "calibration")

    def test_cli02_missing_or_wrong_argument(self):
        for arguments in (["inputs"], ["inputs", "outputs"], ["inputs", "outputs", "model"], []):
            with self.subTest(arguments=arguments), redirect_stderr(io.StringIO()) as errors:
                with self.assertRaises(SystemExit) as stop:
                    main.parse_arguments(arguments)
                self.assertEqual(stop.exception.code, 2)
                self.assertIn("usage: python main.py", errors.getvalue())

    def test_cli03_types_are_the_modes(self):
        self.assertEqual(main.RUN_TYPES, MODES)
        self.assertEqual(MODES, (CALIBRATION, DECISION_HELPER))


class RunFolder(unittest.TestCase):
    def test_cli04_run_folder_names(self):
        now = datetime(2027, 1, 15, 10, 15, 0)
        settings = RunSettings(run_name="multiline_2027")
        outputs = Path("base")
        self.assertEqual(resolve_output_dir(outputs, settings, now), outputs / "multiline_2027_20270115_101500")
        self.assertEqual(resolve_output_dir(outputs, settings, now, DECISION_RUN_SUFFIX),
                         outputs / f"multiline_2027_{DECISION_RUN_SUFFIX}_20270115_101500")
        self.assertEqual(resolve_output_dir(outputs, None, now), outputs / "run_20270115_101500")
        self.assertEqual(run_folder(outputs, Path("exact"), settings, now), Path("exact"))
        self.assertEqual(run_folder(outputs, None, settings, now), outputs / "multiline_2027_20270115_101500")
        with self.assertRaises(ValueError):
            run(DATA_DIR)

    def test_cli05_run_creates_a_dated_folder_in_the_outputs(self):
        work = Path(tempfile.mkdtemp())
        try:
            outputs = work / "outputs"
            with redirect_stderr(io.StringIO()):
                code = run(DATA_DIR, outputs, mode=DECISION_HELPER)
            self.assertEqual(code, 0)
            folders = [path for path in outputs.iterdir() if path.is_dir()]
            self.assertEqual(len(folders), 1)
            self.assertRegex(folders[0].name, rf"_{DECISION_RUN_SUFFIX}_\d{{8}}_\d{{6}}$")
            self.assertTrue((folders[0] / DECISION_REPORT_FILE).is_file())
        finally:
            shutil.rmtree(work)

    def test_cli06_old_output_folder_row_is_ignored(self):
        work = Path(tempfile.mkdtemp())
        try:
            inputs = work / "inputs"
            inputs.mkdir()
            shutil.copy(DATA_DIR / PARAMETERS_FILE, inputs / PARAMETERS_FILE)
            workbook = load_workbook(inputs / PARAMETERS_FILE)
            workbook[RUN_SHEET].append(["output_folder", "RUN", "Output folder", r"D:\Multiline\outputs"])
            workbook.save(inputs / PARAMETERS_FILE)
            log = IssueLog()
            settings = read_run_settings(inputs, log, read_parameters(inputs, log))
            self.assertIsNotNone(settings)
            self.assertEqual(log.errors, [])
            self.assertFalse(hasattr(settings, "output_dir"))
        finally:
            shutil.rmtree(work)


if __name__ == "__main__":
    unittest.main()
