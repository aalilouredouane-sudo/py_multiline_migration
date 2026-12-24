"""Current-format copies of input folders of the R tool, for the tests and the parity scripts.

The tool reads the current format only; an R input folder (one user_choice_parameters.xlsx per
peril) is converted once with tool/convert_r_inputs.py. The frozen test cases
(validation/tests/data/inputs) and the R reference runs stay in the R format (R reads them): the
tests and scripts that give them to the Python tool convert them first, with the same converter.
"""

import atexit
import shutil
import tempfile
from pathlib import Path

import paths  # noqa: F401 - puts the tool folder on sys.path
from multiline.inputs.legacy import convert_legacy_inputs

_CACHE = {}
_WORK_DIR = None


def _work_dir():
    """Temporary directory of this process (created on first use, removed at exit)."""
    global _WORK_DIR
    if _WORK_DIR is None:
        _WORK_DIR = Path(tempfile.mkdtemp(prefix="converted_inputs_"))
        atexit.register(shutil.rmtree, _WORK_DIR, ignore_errors=True)
    return _WORK_DIR


def converted(r_folder, target=None):
    """Current-format copy of the R input folder r_folder (unchanged): its path.

    target: folder to write (must not exist or be empty); by default a folder of a temporary
    directory of this process, removed at exit, and the same copy is returned for the same
    r_folder (converted once per process).
    """
    r_folder = Path(r_folder).resolve()
    if target is not None:
        convert_legacy_inputs(r_folder, Path(target))
        return Path(target)
    if r_folder not in _CACHE:
        folder = _work_dir() / str(len(_CACHE)) / r_folder.name
        convert_legacy_inputs(r_folder, folder)
        _CACHE[r_folder] = folder
    return _CACHE[r_folder]


def converted_test_cases():
    """Folder holding the test cases of validation/tests/data/inputs (multi_peril, multi_lob, mixed),
    each converted on its own to the current format (one parameters.xlsx per case); converted once
    per process, in the temporary directory of this process."""
    root = _work_dir() / "test_cases"
    if not root.is_dir():
        for case in sorted((paths.TEST_DATA_DIR / "inputs").iterdir()):
            if case.is_dir():
                convert_legacy_inputs(case, root / case.name)
    return root
