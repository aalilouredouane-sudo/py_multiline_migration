"""Multiline man-made CAT model - entry point.

Entities never edit this file: the model settings are read from the input folder
(parameters.xlsx: sheet Run for the run settings, sheet Perils with one row per peril).

Usage (command prompt in the tool folder; "py" instead of "python" on Windows if python is not found):
    python main.py <inputs> <outputs> calibration
        full run: calibration, simulation, catfiles, reports
    python main.py <inputs> <outputs> decision-helper
        which severity law for each LoB (no simulation, a few seconds): see docs/decision_helper.md

<inputs>  : input folder (parameters.xlsx and one folder per peril)
<outputs> : output folder; each run writes a new folder <run name>_<date> in it
            (<run name>_decision_helper_<date> for the decision helper)
"""

import argparse
import importlib.util
import subprocess
import sys
from pathlib import Path

MINIMUM_PYTHON = (3, 11)
PROJECT_DIR = Path(__file__).resolve().parent

# pip package name -> import name
REQUIRED_PACKAGES = {
    "numpy": "numpy",
    "scipy": "scipy",
    "pandas": "pandas",
    "openpyxl": "openpyxl",
}


def check_python_version():
    """Stop with a clear message on a Python older than MINIMUM_PYTHON."""
    if sys.version_info < MINIMUM_PYTHON:
        sys.exit(f"Python {'.'.join(map(str, MINIMUM_PYTHON))} or later is needed (this is Python "
                 f"{sys.version.split()[0]}): install a recent Python from python.org and run again.")


def ensure_dependencies():
    """Install the missing third-party packages listed in requirements.txt."""
    missing = [pip_name for pip_name, module in REQUIRED_PACKAGES.items() if importlib.util.find_spec(module) is None]
    if not missing:
        return
    print(f"Installing missing packages: {', '.join(missing)}")
    command = [sys.executable, "-m", "pip", "install", "-r", str(PROJECT_DIR / "requirements.txt")]
    try:
        subprocess.check_call(command)
    except (OSError, subprocess.CalledProcessError):
        sys.exit("The missing packages could not be installed (no internet access, proxy or rights?).\n"
                 f"Install them once by hand, then run again:\n    {' '.join(command)}\n"
                 "If your company uses a proxy, ask your IT support for the pip proxy settings.")


RUN_TYPES = ("calibration", "decision-helper")   # multiline.run.orchestration.MODES (not imported before the checks)


def parse_arguments(arguments):
    parser = argparse.ArgumentParser(
        prog="python main.py", description="Multiline man-made CAT model.",
        epilog=r"example: python main.py D:\Multiline\inputs_2027 D:\Multiline\outputs calibration")
    parser.add_argument("inputs", help="input folder (parameters.xlsx and one folder per peril)")
    parser.add_argument("outputs", help="output folder: each run writes a new folder <run name>_<date> in it")
    parser.add_argument("type", choices=RUN_TYPES,
                        help="calibration: full run; decision-helper: which severity law for each LoB, no simulation")
    options = parser.parse_args(arguments)
    options.inputs = Path(options.inputs).expanduser().resolve()
    options.outputs = Path(options.outputs).expanduser().resolve()
    return options


if __name__ == "__main__":
    check_python_version()
    ensure_dependencies()

    from multiline.run.orchestration import run

    options = parse_arguments(sys.argv[1:])
    exit_code = run(options.inputs, options.outputs, mode=options.type)
    sys.exit(exit_code)
