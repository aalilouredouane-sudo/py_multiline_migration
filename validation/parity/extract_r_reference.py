"""Freeze light extracts of the R reference runs into tests/data/r_reference.

The full R outputs (produced by validation/parity/run_r_reference.py) are large and live outside
the repository. The parity tests only need a few small, stable files per peril:

    frequency.csv           peril frequency (R dump of the RData)
    lob_frequency.csv       per-LoB thinned frequency (R dump)
    severity_fits.csv       every fitted severity model, long format (R dump)
    scenario_backtest.csv   simulated vs input scenario losses
    correlation_backtest.csv simulated correlation matrix
    downsizing_backtest.csv AEP before / after downsizing
    aep_oep.csv             full-size AEP / OEP per return period
    catfile_summary.csv     row count, sum, max and non-zero count per LoB
    remetrica_catfile.csv   the ReMetrica catfile itself, copied byte for byte (catfile
                            format, downsizing and STEC parity)

All CSV files are rewritten in English format (comma separator, dot decimal), except
remetrica_catfile.csv, kept as R wrote it.

Usage:
    python3 validation/parity/extract_r_reference.py [case ...]      (default: every case found)
"""

import shutil
import subprocess
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # validation/: folders of the repository
import paths  # noqa: E402
REPO_DIR = paths.REPO_DIR
R_OUTPUT_ROOT = paths.OUTPUT_ROOT / "r_reference" / "calibration"
REFERENCE_ROOT = paths.REFERENCE_DIR
DUMP_SCRIPT = paths.PARITY_DIR / "dump_r_fits.R"

# R report file name fragment -> extract file name
REPORT_FILES = {
    "Indvidual scenarios - Simulated RPs check": "scenario_backtest.csv",
    "Simul. correl. check": "correlation_backtest.csv",
    "Catfile downsizing step - AEP check": "downsizing_backtest.csv",
    "Full simulation size - AEP and OEP": "aep_oep.csv",
}


def read_r_csv(path):
    """Read a CSV written by the R tool, whatever its regional format."""
    first_line = path.read_text(encoding="utf-8", errors="replace").splitlines()[0]
    if ";" in first_line:
        return pd.read_csv(path, sep=";", decimal=",")
    return pd.read_csv(path)


def summarise_catfile(catfile_path):
    catfile = read_r_csv(catfile_path)
    lob_columns = [c for c in catfile.columns if c not in ("Model_ID", "Year", "EventID")]
    rows = [
        {
            "lob": lob,
            "event_rows": len(catfile),
            "distinct_years": catfile["Year"].nunique(),
            "loss_sum": catfile[lob].sum(),
            "loss_max": catfile[lob].max(),
            "nonzero_events": int((catfile[lob] > 0).sum()),
        }
        for lob in lob_columns
    ]
    return pd.DataFrame(rows)


def extract_peril(peril_dir, target_dir):
    reporting_dir = peril_dir / "Central" / "Outputs" / "3.Reporting"
    if not reporting_dir.is_dir():
        print(f"  [skip] no reporting folder in {peril_dir}")
        return
    if target_dir.exists():
        shutil.rmtree(target_dir)
    target_dir.mkdir(parents=True)

    rdata_files = sorted(reporting_dir.glob("*full_run_data.RData"))
    if len(rdata_files) != 1:
        raise RuntimeError(f"Expected one RData file in {reporting_dir}, found {len(rdata_files)}")
    subprocess.run(
        ["Rscript", str(DUMP_SCRIPT), str(rdata_files[0]), str(target_dir)],
        check=True,
        capture_output=True,
        text=True,
    )

    for fragment, extract_name in REPORT_FILES.items():
        matches = [p for p in reporting_dir.glob("*.csv") if fragment in p.name]
        if len(matches) != 1:
            raise RuntimeError(f"Expected one '{fragment}' file in {reporting_dir}, found {len(matches)}")
        table = read_r_csv(matches[0])
        # R writes row names as an unnamed first column (correlation matrix)
        if table.columns[0].startswith("Unnamed"):
            table = table.rename(columns={table.columns[0]: "lob"})
        table.to_csv(target_dir / extract_name, index=False)

    catfiles = sorted((reporting_dir / "Remetrica").glob("*.csv"))
    if len(catfiles) != 1:
        raise RuntimeError(f"Expected one ReMetrica catfile in {reporting_dir}, found {len(catfiles)}")
    summary = summarise_catfile(catfiles[0])
    summary.insert(0, "catfile_name", catfiles[0].name)
    summary.to_csv(target_dir / "catfile_summary.csv", index=False)
    shutil.copyfile(catfiles[0], target_dir / "remetrica_catfile.csv")
    print(f"  {peril_dir.name}: {len(list(target_dir.iterdir()))} files")


def main(cases):
    if not R_OUTPUT_ROOT.is_dir():
        sys.exit(f"R reference outputs not found in {R_OUTPUT_ROOT}: run validation/parity/run_r_reference.py first")
    cases = cases or sorted(p.name for p in R_OUTPUT_ROOT.iterdir() if (p / "outputs").is_dir())
    for case in cases:
        print(f"Case {case}")
        for peril_dir in sorted((R_OUTPUT_ROOT / case / "outputs").iterdir()):
            if peril_dir.is_dir():
                extract_peril(peril_dir, REFERENCE_ROOT / case / peril_dir.name)


if __name__ == "__main__":
    main(sys.argv[1:])
