"""Freeze R calibration results for the unit tests (no R needed to run the tests).

Runs the R fitting functions (validation/parity/r_eval_calibration.R) on a subset of the grid of
validation/parity/compare_calibration_with_r.py, and R's optim() on the Nelder-Mead test functions
(validation/parity/dump_r_optim.R). Writes tests/data/r_reference/calibration/:

    cases.csv    scenario cases (numbers in hexadecimal notation)
    r_fits.csv   R results per case and law (hexadecimal)
    optim.csv    R optim() results on the Nelder-Mead test functions

Usage:
    python3 validation/parity/dump_r_calibration.py [--r-functions <R tool 02_functions folder>]
"""

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # validation/: folders of the repository
import paths  # noqa: E402
REPO_DIR = paths.REPO_DIR

import compare_calibration_with_r as comparison  # noqa: E402

OUTPUT_DIR = paths.REFERENCE_DIR / "calibration"
SUBSET = {"rp1": [2.0, 20.0, 250.0], "rp2 / rp1": [5.0], "loss1 / threshold": [2.0, 100.0],
          "loss2 / loss1": [3.0, 20.0], "pml / loss2": [1.0, 10.0]}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--r-functions", type=Path, default=comparison.DEFAULT_R_FUNCTIONS)
    args = parser.parse_args()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    cases = comparison.build_cases()
    keep = (cases["rp1"].isin(SUBSET["rp1"]) & (cases["rp2"] / cases["rp1"]).isin(SUBSET["rp2 / rp1"])
            & (cases["loss1"] / cases["threshold"]).round(9).isin(SUBSET["loss1 / threshold"])
            & (cases["loss2"] / cases["loss1"]).round(9).isin(SUBSET["loss2 / loss1"])
            & (cases["pml"] / cases["loss2"]).round(9).isin(SUBSET["pml / loss2"]))
    cases = cases[keep].reset_index(drop=True)
    exchange = comparison.exchange_frame(cases)
    exchange.to_csv(OUTPUT_DIR / "cases.csv", index=False)
    subprocess.run(["Rscript", str(paths.PARITY_DIR / "r_eval_calibration.R"), str(args.r_functions),
                    str(OUTPUT_DIR)], check=True)
    subprocess.run(["Rscript", str(paths.PARITY_DIR / "dump_r_optim.R"), str(OUTPUT_DIR / "optim.csv")], check=True)
    print(f"{len(cases)} cases frozen in {OUTPUT_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
