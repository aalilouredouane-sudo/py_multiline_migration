"""Entry point and run orchestration."""

import csv
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import paths
from multiline.inputs.reading import find_peril_dirs
from multiline.run.orchestration import run
from converted_inputs import converted_test_cases
from tests.builders import modified_lobs, write_peril, write_run_settings
from tests.evidence import TraceableTestCase

REPO_DIR = paths.REPO_DIR
INPUTS_DIR = converted_test_cases()

EXPECTED_PERILS = {
    "mixed": ["Aviation", "Construction", "Health-PA-WC", "Marine"],
    "multi_lob": ["Construction"],
    "multi_peril": ["Aviation", "Health-PA-WC", "Marine"],
}


class TestPipeline(TraceableTestCase):
    def test_missing_input_folder_is_reported_without_crash(self):
        """[APP-001] A missing input folder is reported cleanly

        Purpose: entities must get a clear message, not a Python traceback, when the input
            folder does not exist.
        Source: migration requirement (controls that avoid useless crashes).
        Expected: run() returns exit code 1 and raises no exception.
        """
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertLogs("multiline", level="ERROR") as logs:
                exit_code = run(Path(tmp) / "does_not_exist", output_dir=Path(tmp) / "out")
        self.check_equal("exit code", exit_code, 1)
        self.check_true("error message names the folder", "Input folder not found" in logs.output[0], logs.output[0])

    def test_peril_folders_are_discovered(self):
        """[APP-002] Every peril folder of an input folder is discovered

        Purpose: a run must process all perils provided by the entity, at any depth.
        Source: generated test inputs (tests/data/generate_test_inputs.py).
        Expected: the perils found for each test case are exactly the generated ones.
        """
        for case, expected in EXPECTED_PERILS.items():
            found = [path.name for path in find_peril_dirs(INPUTS_DIR / case)]
            self.check_equal(f"{case}: perils found", found, expected)

    def test_main_runs_on_a_test_case(self):
        """[APP-003] main.py runs end to end from the command line

        Purpose: the entry point used by entities starts, installs nothing when the
            dependencies are present, and exits successfully on a valid input folder.
        Source: main.py usage (python main.py path/to/inputs).
        Expected: exit code 0 and a run.log written in the default outputs folder next
            to the input folder.
        """
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            shutil.copytree(INPUTS_DIR / "multi_peril", inputs)
            completed = subprocess.run(
                [sys.executable, str(paths.TOOL_DIR / "main.py"), str(inputs)],
                capture_output=True,
                text=True,
                timeout=120,
            )
            logs = list((Path(tmp) / "outputs").glob("run_*/run.log"))
            self.check_equal("exit code", completed.returncode, 0)
            self.check_equal("run.log files written", len(logs), 1)

    def test_peril_with_errors_does_not_block_the_others(self):
        """[APP-004] A peril with input errors is skipped, the other perils go on

        Purpose: one faulty peril must not prevent the entity from running its other perils.
        Source: migration requirement (controls that avoid useless crashes).
        Expected: exit code 1, the faulty peril reported ERROR and the valid one OK in the log,
            and input_checks.csv listing the error of the faulty peril only.
        """
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            write_peril(inputs / "good")
            write_peril(inputs / "bad", parameters={"zone": "WORLDWIDE"}, lobs=modified_lobs(Hull={"loss2": 1e6}))
            output = Path(tmp) / "out"
            with self.assertLogs("multiline", level="INFO") as logs:
                exit_code = run(inputs, output_dir=output)
            self.check_equal("exit code", exit_code, 1)
            summary = [line for line in logs.output if line.startswith("INFO:multiline:  ") and "  " in line[17:]]
            self.check_true("good peril OK", any("good" in line and line.rstrip().endswith("OK") for line in summary),
                            summary)
            self.check_true("bad peril ERROR", any("bad" in line and line.rstrip().endswith("ERROR") for line in summary),
                            summary)
            with open(output / "input_checks.csv", encoding="utf-8") as handle:
                rows = [row for row in csv.DictReader(handle) if row["severity"] == "ERROR"]
            self.check_equal("perils with errors in input_checks.csv", sorted({row["peril"] for row in rows}), ["bad"])
            self.check_equal("error code", sorted({row["code"] for row in rows}), ["CHK-SCENARIO-VALUES"])

    def test_outputs_of_the_check_step(self):
        """[APP-005] The run keeps a snapshot of the inputs and the list of input checks

        Purpose: traceability: the outputs must show exactly which inputs were used (also the
            base of the future year-on-year analysis).
        Source: migration decision on the output layout (inputs_snapshot, run.log, checks).
        Expected: inputs_snapshot is an exact copy of the input files, input_checks.csv and
            run.log exist, and the snapshot is not taken as a peril by a later run.
        """
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            shutil.copytree(INPUTS_DIR / "mixed", inputs)
            output = inputs / "results"  # output folder inside the input folder
            exit_code = run(inputs, output_dir=output)
            self.check_equal("exit code", exit_code, 0)
            originals = sorted(p.relative_to(inputs).as_posix() for p in inputs.rglob("*")
                               if p.is_file() and "results" not in p.relative_to(inputs).parts)
            copied = sorted(p.relative_to(output / "inputs_snapshot").as_posix()
                            for p in (output / "inputs_snapshot").rglob("*") if p.is_file())
            self.check_equal("snapshot files", copied, originals)
            self.check_true("input_checks.csv written", (output / "input_checks.csv").is_file())
            self.check_true("run.log written", (output / "run.log").is_file())
            found = [p.relative_to(inputs).as_posix() for p in find_peril_dirs(inputs)]
            self.check_equal("perils found after the run", found, EXPECTED_PERILS["mixed"])

    def test_invalid_run_settings_stop_the_run(self):
        """[APP-006] Invalid run settings stop the run with a clear message

        Purpose: run settings apply to every peril; the run must not start with wrong settings.
        Source: multiline/run/orchestration.py; CHK-RUN-SETTINGS.
        Expected: exit code 1, the error and "fix parameters.xlsx" in the log, no exception.
        """
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            write_peril(inputs / "peril")
            write_run_settings(inputs, {"simulated_years": 1_000_000, "catfile_years": 30_000})
            with self.assertLogs("multiline", level="ERROR") as logs:
                exit_code = run(inputs, output_dir=Path(tmp) / "out")
            self.check_equal("exit code", exit_code, 1)
            text = " ".join(logs.output)
            self.check_true("settings error logged", "CHK-RUN-SETTINGS" in text, text)
            self.check_true("instruction logged", "fix parameters.xlsx" in text, text)


    def test_perils_sheet_errors_do_not_stop_valid_perils(self):
        """[APP-007] Errors of the Perils sheet are reported while the valid perils go on

        Purpose: a wrong row in parameters.xlsx (e.g. a misspelt folder) must not block the
            perils that are correct, but the run must end in error so it is not missed.
        Source: migration decision of 2026-12-21 (single parameters.xlsx); multiline/run/orchestration.py.
        Expected: exit code 1; the valid peril reported OK in the log; input_checks.csv holds
            the CHK-PERIL-FOLDER error on the "(run)" line with the Excel row.
        """
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            write_peril(inputs / "Aviation")
            write_peril(inputs / "Marine", parameters={"peril": "Marine"})
            shutil.rmtree(inputs / "Marine")  # row kept in the Perils sheet, folder gone
            output = Path(tmp) / "out"
            with self.assertLogs("multiline", level="INFO") as logs:
                exit_code = run(inputs, output_dir=output)
            self.check_equal("exit code", exit_code, 1)
            text = "\n".join(logs.output)
            self.check_true("valid peril OK", "- Aviation: OK" in text, text)
            with open(output / "input_checks.csv", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            run_rows = [row for row in rows if row["peril"] == "(run)" and row["code"] == "CHK-PERIL-FOLDER"]
            self.check_equal("run-level error", len(run_rows), 1)
            self.check_true("Excel row given", run_rows[0]["location"].startswith("row "), run_rows[0])

    def test_output_folder_inside_the_inputs(self):
        """[APP-008] An output folder inside the input folder is never copied into the inputs snapshot

        Purpose: an entity may choose an output folder inside its input folder (Run sheet,
            relative path); each run must not copy the previous runs (catfiles included)
            into its inputs snapshot, nor read them as inputs.
        Source: migration plan (inputs snapshot for traceability, phase 1); found in the
            code review of phase 7.
        Expected: output folder "outputs" (relative: inside the input folder), two runs
            of the same inputs: exit code 0 twice, two run folders; the snapshot of the
            second run holds Aviation and parameters.xlsx only (no "outputs"); one peril
            read each time.
        """
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            write_peril(inputs / "Aviation")
            write_run_settings(inputs, {"simulated_years": 10_000, "catfile_years": 1_000, "plots": "No",
                                        "output_folder": "outputs"})
            codes = []
            for _ in range(2):
                with self.assertLogs("multiline", level="INFO") as logs:
                    codes.append(run(inputs))
                self.check_true("one peril read", any("Reading and checking 1 peril folder(s)" in line
                                                      for line in logs.output))
                time.sleep(1.1)   # run folders are named to the second
            runs = sorted((inputs / "outputs").iterdir())
            self.check_equal("exit codes", codes, [0, 0])
            self.check_equal("run folders", len(runs), 2)
            self.check_equal("snapshot of the second run", sorted(p.name for p in (runs[1] / "inputs_snapshot").iterdir()),
                             ["Aviation", "parameters.xlsx"])


if __name__ == "__main__":
    unittest.main()
