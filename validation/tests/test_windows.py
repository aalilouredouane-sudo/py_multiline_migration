"""Windows robustness: the entities run the tool on Windows PCs (phase 7).

These tests reproduce the Windows situations that can break a run (forbidden characters in
folder names, 260-character paths, Excel lock files, folders that cannot be created, a
console that cannot show every character, the launcher) so that each one gives a clear
message instead of a crash.
"""

import importlib.util
import io
import logging
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

import main
import multiline.run.orchestration as run_module
import paths
from multiline.common.logs import SafeStreamHandler
from multiline.inputs.reading import safe_folder_name
from multiline.run.orchestration import UNEXPECTED_ERROR_EXIT_CODE, WINDOWS_MAX_PATH, run
from tests.builders import write_peril, write_run_settings
from tests.evidence import TraceableTestCase

REPO = paths.REPO_DIR
FAST_RUN = {"simulated_years": 10_000, "catfile_years": 1_000, "plots": "No"}


def quiet_run(inputs, output=None):
    with unittest.TestCase().assertLogs("multiline", level="DEBUG") as logs:
        exit_code = run(inputs, output_dir=output)
    return exit_code, logs.output


def checks(output):
    return pd.read_csv(output / "input_checks.csv")


class TestWindowsNames(TraceableTestCase):
    def test_run_name_valid_on_windows(self):
        """[WIN-001] A run name that Windows refuses as a folder name is corrected, the run goes on

        Purpose: the run name (free text in the Run sheet) names the output folder; Windows
            refuses some characters and names that other systems accept, which would stop the
            run when the folder is created.
        Source: Microsoft documentation "Naming files, paths, and namespaces" (forbidden
            characters < > : " / \\ | ? *, control characters, trailing dot or space,
            reserved names CON, PRN, AUX, NUL, COM1-9, LPT1-9, also with an extension).
        Expected: "FY2027: test?" -> "FY2027_ test_", "a/b\\c" -> "a_b_c", "con" -> "con_",
            "Nul.txt" -> "Nul.txt_", "run." -> "run", "..." -> "run" (default), "Run 2027"
            unchanged; a run named "FY2027: test?" writes its outputs in a folder
            "FY2027_ test__<timestamp>", with warning CHK-RUN-NAME in input_checks.csv and
            exit code 0.
        """
        cases = {"FY2027: test?": "FY2027_ test_", "a/b\\c": "a_b_c", "con": "con_", "Nul.txt": "Nul.txt_",
                 "run.": "run", "...": "run", "Run 2027": "Run 2027"}
        for text, expected in cases.items():
            self.check_equal(f"safe_folder_name({text!r})", safe_folder_name(text), expected)
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            write_peril(inputs / "Aviation")
            write_run_settings(inputs, {**FAST_RUN, "run_name": "FY2027: test?"})
            exit_code, _ = quiet_run(inputs)
            folders = [path.name for path in (Path(tmp) / "outputs").iterdir()]
            self.check_equal("exit code", exit_code, 0)
            self.check_true("output folder name", len(folders) == 1 and folders[0].startswith("FY2027_ test__"),
                            folders)
            codes = checks(Path(tmp) / "outputs" / folders[0])["code"].tolist()
            self.check_true("warning CHK-RUN-NAME", "CHK-RUN-NAME" in codes, codes)

    def test_long_paths_are_announced(self):
        """[WIN-002] Paths longer than Windows accepts by default are announced before the writing

        Purpose: by default Windows refuses file paths longer than 259 characters; an entity
            with a deep output folder must know why a file could not be written, and how to
            avoid it.
        Source: Microsoft documentation "Maximum Path Length Limitation" (MAX_PATH = 260
            characters including the terminating null).
        Expected: WINDOWS_MAX_PATH = 259; with an output folder of about 200 characters:
            warning RUN-PATH-LENGTH for the inputs snapshot (run level, "(run)" in
            input_checks.csv) and for the outputs
            of the peril (with the longest path and the hint to choose a shorter output
            folder); the run still ends with exit code 0; with a short output folder: no
            RUN-PATH-LENGTH.
        """
        self.check_equal("limit", WINDOWS_MAX_PATH, 259)
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            write_peril(inputs / "Aviation")
            write_run_settings(inputs, FAST_RUN)
            deep = Path(tmp) / ("very_long_output_folder_name_" * 7)[:190]
            exit_code, _ = quiet_run(inputs, deep / "run")
            found = checks(deep / "run")
            long = found[found["code"] == "RUN-PATH-LENGTH"]
            self.check_equal("exit code", exit_code, 0)
            self.check_equal("RUN-PATH-LENGTH for the snapshot and the peril", sorted(long["peril"].tolist()),
                             ["(run)", "Aviation"])
            self.check_true("hint", long["hint"].str.contains("shorter output folder").all())
            exit_code, _ = quiet_run(inputs, Path(tmp) / "short")
            self.check_true("no warning with a short folder",
                            "RUN-PATH-LENGTH" not in checks(Path(tmp) / "short")["code"].tolist())

    def test_excel_lock_files_are_ignored(self):
        """[WIN-003] Excel lock files (~$...) in the input folder are ignored

        Purpose: while an entity keeps parameters.xlsx or a CSV open in Excel, Windows Excel
            leaves a hidden lock file ~$<name> next to it, which other programs cannot copy.
        Source: behaviour of Microsoft Excel on Windows (owner file ~$<file name>).
        Expected: lock files ~$parameters.xlsx (root) and ~$Distributions_LoB.csv (peril
            folder) present: exit code 0, no RUN-SNAPSHOT warning, no lock file in
            inputs_snapshot, the peril read normally.
        """
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            write_peril(inputs / "Aviation")
            write_run_settings(inputs, FAST_RUN)
            (inputs / "~$parameters.xlsx").write_bytes(b"\x00lock")
            (inputs / "Aviation" / "~$Distributions_LoB.csv").write_bytes(b"\x00lock")
            output = Path(tmp) / "out"
            exit_code, _ = quiet_run(inputs, output)
            self.check_equal("exit code", exit_code, 0)
            self.check_equal("lock files in the snapshot",
                             [path.name for path in (output / "inputs_snapshot").rglob("~$*")], [])
            self.check_true("no RUN-SNAPSHOT", "RUN-SNAPSHOT" not in checks(output)["code"].tolist())


class TestWindowsFailures(TraceableTestCase):
    def test_output_folder_cannot_be_created(self):
        """[WIN-004] An output folder that cannot be created stops the run with a clear message

        Purpose: an output folder on a network drive that is not connected, or where the
            user may not write, must not end in a Python traceback.
        Source: migration plan (controls that avoid useless crashes).
        Expected: output folder below an existing file (cannot be created on any system):
            exit code 1, error "Output folder cannot be created: <folder>" with the advice to
            check the drive and the rights, no traceback in the messages.
        """
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            write_peril(inputs / "Aviation")
            write_run_settings(inputs, FAST_RUN)
            blocker = Path(tmp) / "blocker"
            blocker.write_text("a file, not a folder")
            exit_code, log = quiet_run(inputs, blocker / "run")
            self.check_equal("exit code", exit_code, 1)
            self.check_true("clear message", any("Output folder cannot be created" in line and "drive" in line
                                                 for line in log), log)
            self.check_true("no traceback", not any("Traceback" in line for line in log))

    def test_unexpected_error(self):
        """[WIN-005] An unexpected error gives a clear message and its details in run.log

        Purpose: a bug or an unforeseen situation must not show a raw Python traceback to
            the entity: the console says what to do, run.log keeps the details for the
            model owner.
        Source: migration plan (controls that avoid useless crashes).
        Expected: the calibration raises RuntimeError("boom"): exit code 2
            (UNEXPECTED_ERROR_EXIT_CODE); console error "Unexpected error: the run stopped.
            Please send run.log"; no traceback on the console; run.log holds the traceback
            with RuntimeError: boom; Ctrl+C (KeyboardInterrupt) gives "Run interrupted by
            the user." and exit code 2.
        """
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            write_peril(inputs / "Aviation")
            write_run_settings(inputs, FAST_RUN)
            output = Path(tmp) / "out"
            console = io.StringIO()
            with mock.patch.object(run_module, "calibrate_peril", side_effect=RuntimeError("boom")), \
                    mock.patch("sys.stderr", console):
                exit_code = run(inputs, output_dir=output)
            self.check_equal("exit code", exit_code, UNEXPECTED_ERROR_EXIT_CODE)
            text = console.getvalue()
            self.check_true("console message", "Unexpected error: the run stopped. Please send run.log" in text, text)
            self.check_true("no traceback on the console", "Traceback" not in text)
            run_log = (output / "run.log").read_text(encoding="utf-8")
            self.check_true("traceback in run.log", "Traceback" in run_log and "RuntimeError: boom" in run_log)
            with mock.patch.object(run_module, "calibrate_peril", side_effect=KeyboardInterrupt), \
                    mock.patch("sys.stderr", io.StringIO()) as interrupted:
                exit_code = run(inputs, output_dir=Path(tmp) / "out2")
            self.check_equal("Ctrl+C exit code", exit_code, UNEXPECTED_ERROR_EXIT_CODE)
            self.check_true("Ctrl+C message", "Run interrupted by the user." in interrupted.getvalue())

    def test_console_that_cannot_show_every_character(self):
        """[WIN-006] The console never fails on a character it cannot show

        Purpose: a Windows console often uses the cp1252 code page; a LoB, folder or entity
            name in another script (e.g. Polish, Japanese) must not produce logging errors.
        Source: Python logging (a failed write calls Handler.handleError and prints
            "--- Logging error ---"); Windows code page 1252.
        Expected: message "Kraków Łódź 東京 ✔" written to a cp1252 console: no call to
            handleError, the console shows "Kraków ?ód? ?? ?" (characters outside cp1252
            replaced by "?", ó kept); the same message to a UTF-8 console is unchanged.
        """
        message = "Kraków Łódź 東京 ✔"
        for encoding, expected in (("cp1252", "Kraków ?ód? ?? ?"), ("utf-8", message)):
            raw = io.BytesIO()
            stream = io.TextIOWrapper(raw, encoding=encoding)
            handler = SafeStreamHandler(stream)
            handler.setFormatter(logging.Formatter("%(message)s"))
            with mock.patch.object(handler, "handleError") as handle_error:
                handler.emit(logging.LogRecord("multiline", logging.INFO, "", 0, message, None, None))
            stream.flush()
            self.check_equal(f"{encoding}: logging errors", handle_error.call_count, 0)
            self.check_equal(f"{encoding}: console text", raw.getvalue().decode(encoding).strip(), expected)


class TestLauncher(TraceableTestCase):
    def test_entry_point_messages(self):
        """[WIN-007] main.py stops with a clear message on an old Python or a failed installation

        Purpose: entities install Python themselves, behind the company proxy: a too old
            Python or a pip installation that fails must say what to do.
        Source: README (Python 3.11 or later; the whole suite also passes on Python 3.11 and
            3.14); migration plan (controls that avoid useless crashes).
        Expected: MINIMUM_PYTHON = (3, 11); with Python 3.10: exit with "Python 3.11 or
            later is needed"; with the current Python: no exit; numpy missing and pip
            failing: exit with "could not be installed", the pip command to type and the
            proxy advice, no traceback.
        """
        self.check_equal("minimum Python", main.MINIMUM_PYTHON, (3, 11))
        with mock.patch.object(main.sys, "version_info", (3, 10, 12)):
            with self.assertRaises(SystemExit) as stopped:
                main.check_python_version()
        self.check_true("old Python message", "Python 3.11 or later is needed" in str(stopped.exception.code))
        main.check_python_version()
        self.check_true("current Python accepted", True)

        real_find_spec = importlib.util.find_spec
        with mock.patch.object(main.importlib.util, "find_spec",
                               side_effect=lambda name: None if name == "numpy" else real_find_spec(name)), \
                mock.patch.object(main.subprocess, "check_call",
                                  side_effect=subprocess.CalledProcessError(1, "pip")), \
                mock.patch("builtins.print"):
            with self.assertRaises(SystemExit) as stopped:
                main.ensure_dependencies()
        text = str(stopped.exception.code)
        self.check_true("pip failure message", "could not be installed" in text and "pip install -r" in text
                        and "proxy" in text, text)

    def test_windows_launcher(self):
        """[WIN-008] run_multiline.bat runs main.py on Windows by double-click or drag and drop

        Purpose: optional launcher for the entities (decision of 2026-12-22): double-click
            runs the "inputs" folder next to it, an input folder dropped on it is passed to
            main.py; the window stays open to read the summary. python main.py stays the
            documented way.
        Source: Windows cmd.exe syntax (CRLF line endings, %~dp0, %*, ERRORLEVEL); Python
            launcher py (python.org installer).
        Expected: every line ends with CRLF (and .gitattributes keeps *.bat in CRLF); it
            goes to its own folder (cd /d "%~dp0"), prefers "py -3" then "python", says how
            to install Python when none is found, runs "main.py %*", pauses, and returns the
            exit code of main.py (exit /b %EXIT_CODE%).
        """
        data = (paths.TOOL_DIR / "run_multiline.bat").read_bytes()
        self.check_true("CRLF line endings", data.endswith(b"\r\n") and data.count(b"\n") == data.count(b"\r\n"))
        self.check_true(".gitattributes keeps *.bat in CRLF",
                        "*.bat text eol=crlf" in (REPO / ".gitattributes").read_text())
        text = data.decode("ascii")
        for fragment in ('cd /d "%~dp0"', 'set "PYTHON=py -3"', 'set "PYTHON=python"', "python.org",
                         "%PYTHON% main.py %*", 'set "EXIT_CODE=%ERRORLEVEL%"', "pause", "exit /b %EXIT_CODE%"):
            self.check_true(f"contains {fragment}", fragment in text)
        self.check_true("python only when py is missing",
                        text.index('set "PYTHON=py -3"') < text.index("if not defined PYTHON ("))


if __name__ == "__main__":
    unittest.main()
