"""Run the legacy R multiline tool on a test input case to produce reference outputs.

The R entry scripts contain hard-coded Windows paths (eFrame local runs). This runner
writes a patched copy of the entry script with local paths, leaving the R sources untouched.

Usage:
    python validation/parity/run_r_reference.py <case> [--tool calibration|helper]
    python validation/parity/run_r_reference.py all
    python validation/parity/run_r_reference.py path/to/input_folder    (an input folder outside the repository,
                                                             e.g. the real example granularity1)

Outputs: ../o_py_multiline_migration/r_reference/<tool>/<case>/{inputs,outputs,run.log}
"""

import argparse
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # validation/: folders of the repository
import paths  # noqa: E402
REPO = paths.REPO_DIR
CASES_DIR = paths.TEST_DATA_DIR / "inputs"
OUTPUT_ROOT = paths.OUTPUT_ROOT / "r_reference"
R_TOOL = paths.R_TOOL_DIR
ENTRY_SCRIPTS = {
    "calibration": R_TOOL / "calibration" / "PS6_multiline_main_eframe_Local.R",
    "helper": R_TOOL / "severity choice" / "PS6_multiline_severity_choice_eframe_Local.R",
}


def patch_script(source, inputs_dir, outputs_dir, functions_dir):
    """Replace the hard-coded path assignments and the unzip call of the entry script."""
    replacements = {
        r"^(\s*)zip_file\s*<-.*$": r'\1zip_file <- ""',
        r"^(\s*)dest_dir_tmp\s*<-.*$": rf'\1dest_dir_tmp <- "{inputs_dir.as_posix()}"',
        r"^(\s*)unzip\(.*$": r"\1# unzip skipped: inputs are provided unzipped",
        r"^(\s*)functions_folder\s*<<-.*$": rf'\1functions_folder <<- "{functions_dir.as_posix()}"',
        r"^(\s*)output_folder_tmp\s*<<-.*$": rf'\1output_folder_tmp <<- "{outputs_dir.as_posix()}/"',
    }
    text = source
    for pattern, repl in replacements.items():
        text, n = re.subn(pattern, repl, text, flags=re.MULTILINE)
        if n != 1:
            raise RuntimeError(f"Expected exactly one match for {pattern!r}, got {n}")
    return text


def case_source(case):
    """(name, input folder) of a test case name or of an input folder path."""
    if (CASES_DIR / case).is_dir() and not Path(case).is_absolute() and "/" not in case and "\\" not in case:
        return case, CASES_DIR / case
    path = Path(case).expanduser().resolve()
    if not path.is_dir():
        raise SystemExit(f"Input folder not found: {path}")
    return path.name, path


def disable_aoc(user_choice):
    """AoC_bool = No in a copied legacy user_choice file: the Python tool ignores the AoC, and R
    would need the inputs of the previous year."""
    if not user_choice.is_file():
        return
    import openpyxl
    workbook = openpyxl.load_workbook(user_choice)
    for sheet in workbook:
        for row in sheet.iter_rows():
            if row and row[0].value == "AoC_bool" and len(row) > 1 and row[1].value != "No":
                print(f"  {user_choice.name}: AoC_bool {row[1].value} -> No (R run without the AoC)")
                row[1].value = "No"
    workbook.save(user_choice)


def run_case(case, tool):
    entry = ENTRY_SCRIPTS[tool]
    case, source = case_source(case)
    work = (OUTPUT_ROOT / tool / case).resolve()
    # safety: only a folder of the R reference output tree may ever be deleted
    if OUTPUT_ROOT.resolve() not in work.parents or source.resolve() in (work, *work.parents) \
            or work in source.resolve().parents:
        raise SystemExit(f"Refused: the work folder {work} is not a sub-folder of {OUTPUT_ROOT} distinct from the "
                         f"inputs {source}")
    if work.exists():
        shutil.rmtree(work)
    inputs_dir, outputs_dir = work / "inputs", work / "outputs"
    if (source / "Multiline_miss_factors.csv").is_file():
        # a peril folder given directly: R expects peril folders inside its input folder
        shutil.copytree(source, inputs_dir / case)
        disable_aoc(inputs_dir / case / "user_choice" / "user_choice_parameters.xlsx")
    else:
        shutil.copytree(source, inputs_dir)
    outputs_dir.mkdir(parents=True)

    patched = patch_script(entry.read_text(encoding="utf-8"), inputs_dir, outputs_dir, entry.parent / "02_functions")
    script = work / "run_patched.R"
    script.write_text(patched, encoding="utf-8")

    log = work / "run.log"
    start = time.time()
    with log.open("w", encoding="utf-8") as fh:
        proc = subprocess.run(["Rscript", str(script)], cwd=work, stdout=fh, stderr=subprocess.STDOUT)
    elapsed = time.time() - start
    status = "OK" if proc.returncode == 0 else f"FAILED (exit {proc.returncode})"
    print(f"[{tool}] {case}: {status} in {elapsed:.0f}s -> {work}")
    return proc.returncode == 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("case", help="test case name (folder of tests/data/inputs) or 'all'")
    parser.add_argument("--tool", choices=sorted(ENTRY_SCRIPTS), default="calibration")
    args = parser.parse_args()
    cases = sorted(p.name for p in CASES_DIR.iterdir() if p.is_dir()) if args.case == "all" else [args.case]
    ok = all([run_case(case, args.tool) for case in cases])
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
