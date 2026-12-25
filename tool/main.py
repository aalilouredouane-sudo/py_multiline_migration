"""Multiline man-made CAT model - entry point.

Entities never edit this file: every setting is read from the input folder
(parameters.xlsx: sheet Run for the run settings, sheet Perils with one row per peril).

Usage:
    python main.py                      uses the "inputs" folder next to this file
    python main.py path/to/inputs       uses the given input folder
    python main.py path/to/inputs --mode decision-helper
                                        which severity law for each LoB (no simulation, a few seconds):
                                        see docs/decision_helper.md
    run_multiline.bat                   Windows: double-click (inputs folder) or drop an input folder on it
"""

import argparse
import importlib.util
import subprocess
import sys
from pathlib import Path

MINIMUM_PYTHON = (3, 11)
PROJECT_DIR = Path(__file__).resolve().parent
DEFAULT_INPUTS_DIR = PROJECT_DIR / "inputs"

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


MODES = ("model", "decision-helper")    # multiline.run.orchestration.MODES (not imported before the checks)


def parse_arguments(arguments):
    parser = argparse.ArgumentParser(prog="python main.py", description="Multiline man-made CAT model.")
    parser.add_argument("inputs", nargs="?", help='input folder (default: the "inputs" folder next to main.py)')
    parser.add_argument("--mode", choices=MODES, default="model",
                        help="model: full run (default); decision-helper: which severity law for each LoB, "
                             "no simulation")
    options = parser.parse_args(arguments)
    options.inputs = Path(options.inputs).expanduser().resolve() if options.inputs else DEFAULT_INPUTS_DIR
    return options


if __name__ == "__main__":
    check_python_version()
    ensure_dependencies()

    from multiline.run.orchestration import run

    options = parse_arguments(sys.argv[1:])
    exit_code = run(options.inputs, mode=options.mode)
    sys.exit(exit_code)
