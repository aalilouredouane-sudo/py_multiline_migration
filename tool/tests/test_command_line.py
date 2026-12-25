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
    CLI-07  missing packages: installed from the "packages" folder next to main.py without internet
            (pip --no-index) when it holds wheels, from the internet otherwise
    CLI-08  a packages folder made for another Python version stops with the name of the right zip,
            before pip is called

Run from the tool folder:
    python -m unittest discover tests -v
"""

import io
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest import mock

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

DATA_DIR = TOOL_DIR.parent / "templates" / "example_inputs" / "current"    # the example of the templates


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


class Packages(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        self.folder = self.work / "packages"
        self.folder.mkdir()

    def tearDown(self):
        shutil.rmtree(self.work)

    def wheel(self, tag):
        (self.folder / f"numpy-2.5.5-{tag}-{tag}-win_amd64.whl").write_bytes(b"")
        (self.folder / "openpyxl-3.1.5-py2.py3-none-any.whl").write_bytes(b"")

    def test_cli07_offline_install_from_the_packages_folder(self):
        self.assertEqual(main.python_tag((3, 12, 1)), "cp312")
        self.assertEqual(main.offline_wheels(self.work / "absent"), [])
        self.assertEqual(main.offline_wheels(self.folder), [])
        online = main.install_command([])
        self.assertNotIn("--no-index", online)
        self.assertEqual(online[-2:], ["-r", str(main.PROJECT_DIR / "requirements.txt")])
        self.wheel(main.python_tag())
        wheels = main.offline_wheels(self.folder)
        self.assertEqual(len(wheels), 2)
        offline = main.install_command(wheels)
        self.assertIn("--no-index", offline)
        self.assertEqual(offline[offline.index("--find-links") + 1], str(main.OFFLINE_PACKAGES_DIR))
        with mock.patch.object(main, "OFFLINE_PACKAGES_DIR", self.folder), \
                mock.patch.object(main.importlib.util, "find_spec", return_value=None), \
                mock.patch.object(main.subprocess, "check_call") as check_call, redirect_stdout(io.StringIO()) as out:
            main.ensure_dependencies()
        command = check_call.call_args.args[0]
        self.assertIn("--no-index", command)
        self.assertIn("packages folder, no internet needed", out.getvalue())

    def test_cli08_packages_of_another_python_version(self):
        self.wheel("cp39")
        with mock.patch.object(main, "OFFLINE_PACKAGES_DIR", self.folder), \
                mock.patch.object(main.importlib.util, "find_spec", return_value=None), \
                mock.patch.object(main.subprocess, "check_call") as check_call:
            with self.assertRaises(SystemExit) as stop:
                main.ensure_dependencies()
        check_call.assert_not_called()
        self.assertIn(f"multiline_packages_{main.python_tag().replace('cp', 'py')}.zip", str(stop.exception.code))


if __name__ == "__main__":
    unittest.main()
