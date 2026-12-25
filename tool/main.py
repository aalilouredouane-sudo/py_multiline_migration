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

Packages (numpy, scipy, pandas, openpyxl): installed at the first run when missing, from the
"packages" folder next to this file when there is one (no internet needed: unzip there the
multiline_packages_py3XX.zip of your Python version), from the internet otherwise. With the
portable Python (multiline_portable_python_<version>.zip unzipped next to this file), they are
already installed: python\\python.exe main.py <inputs> <outputs> <type>.
"""

import argparse
import importlib.util
import subprocess
import sys
from pathlib import Path

MINIMUM_PYTHON = (3, 11)
PROJECT_DIR = Path(__file__).resolve().parent
OFFLINE_PACKAGES_DIR = PROJECT_DIR / "packages"    # wheels of multiline_packages_py3XX.zip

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


def python_tag(version_info=None):
    """Tag of the Python version in the wheel names: cp312 for Python 3.12."""
    version_info = version_info or sys.version_info
    return f"cp{version_info[0]}{version_info[1]}"


def offline_wheels(folder=None):
    """Wheels of the packages folder (default OFFLINE_PACKAGES_DIR; empty when there is none)."""
    folder = Path(folder or OFFLINE_PACKAGES_DIR)
    return sorted(folder.glob("*.whl")) if folder.is_dir() else []


def install_command(wheels):
    """pip command: from the packages folder (no internet) when it holds wheels, else from the internet."""
    command = [sys.executable, "-m", "pip", "install"]
    if wheels:
        command += ["--no-index", "--find-links", str(OFFLINE_PACKAGES_DIR)]
    return command + ["-r", str(PROJECT_DIR / "requirements.txt")]


def ensure_dependencies():
    """Install the missing third-party packages listed in requirements.txt."""
    missing = [pip_name for pip_name, module in REQUIRED_PACKAGES.items() if importlib.util.find_spec(module) is None]
    if not missing:
        return
    wheels = offline_wheels()
    version = f"{sys.version_info[0]}.{sys.version_info[1]}"
    if wheels and not any(f"-{python_tag()}-" in wheel.name for wheel in wheels):
        sys.exit(f"The packages folder ({OFFLINE_PACKAGES_DIR}) is not for this Python (Python {version}): "
                 f"replace it by the one of multiline_packages_{python_tag().replace('cp', 'py')}.zip, or use the "
                 "portable Python, then run again.")
    source = "the packages folder, no internet needed" if wheels else "the internet"
    print(f"Installing missing packages from {source}: {', '.join(missing)}")
    command = install_command(wheels)
    try:
        subprocess.check_call(command)
    except (OSError, subprocess.CalledProcessError):
        if wheels:
            sys.exit("The packages could not be installed from the packages folder (see the messages above).\n"
                     f"Command: {' '.join(command)}\n"
                     "Check that the folder is the one of your Python version, or use the portable Python.")
        sys.exit("The missing packages could not be installed (no internet access, proxy or rights?).\n"
                 f"Install them once by hand, then run again:\n    {' '.join(command)}\n"
                 f"Without internet: unzip multiline_packages_{python_tag().replace('cp', 'py')}.zip in the tool "
                 "folder (it creates the packages folder) and run again, or use the portable Python.\n"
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

    if str(PROJECT_DIR) not in sys.path:     # portable Python: its python3XX._pth decides the search path
        sys.path.insert(0, str(PROJECT_DIR))
    from multiline.run.orchestration import run

    options = parse_arguments(sys.argv[1:])
    exit_code = run(options.inputs, options.outputs, mode=options.type)
    sys.exit(exit_code)
