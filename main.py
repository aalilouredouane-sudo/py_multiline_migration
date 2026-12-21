"""Multiline man-made CAT model - entry point.

Entities never edit this file: every setting is read from the input folder
(parameters.xlsx: sheet Run for the run settings, sheet Perils with one row per peril).

Usage:
    python main.py                      uses the "inputs" folder next to this file
    python main.py path/to/inputs       uses the given input folder
"""

import importlib.util
import subprocess
import sys
from pathlib import Path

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


def ensure_dependencies():
    """Install the missing third-party packages listed in requirements.txt."""
    missing = [pip_name for pip_name, module in REQUIRED_PACKAGES.items() if importlib.util.find_spec(module) is None]
    if not missing:
        return
    print(f"Installing missing packages: {', '.join(missing)}")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", str(PROJECT_DIR / "requirements.txt")])


def resolve_inputs_dir(arguments):
    if len(arguments) > 1:
        sys.exit("Usage: python main.py [path/to/inputs]")
    return Path(arguments[0]).expanduser().resolve() if arguments else DEFAULT_INPUTS_DIR


if __name__ == "__main__":
    ensure_dependencies()

    from multiline.pipeline import run

    exit_code = run(resolve_inputs_dir(sys.argv[1:]))
    sys.exit(exit_code)
