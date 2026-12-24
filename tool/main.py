"""Multiline man-made CAT model - entry point.

Entities never edit this file: every setting is read from the input folder
(parameters.xlsx: sheet Run for the run settings, sheet Perils with one row per peril).

Usage:
    python main.py                      uses the "inputs" folder next to this file
    python main.py path/to/inputs       uses the given input folder
    run_multiline.bat                   Windows: double-click (inputs folder) or drop an input folder on it
"""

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
    "matplotlib": "matplotlib",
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


def resolve_inputs_dir(arguments):
    if len(arguments) > 1:
        sys.exit("Usage: python main.py [path/to/inputs]")
    return Path(arguments[0]).expanduser().resolve() if arguments else DEFAULT_INPUTS_DIR


if __name__ == "__main__":
    check_python_version()
    ensure_dependencies()

    from multiline.run.orchestration import run

    exit_code = run(resolve_inputs_dir(sys.argv[1:]))
    sys.exit(exit_code)
