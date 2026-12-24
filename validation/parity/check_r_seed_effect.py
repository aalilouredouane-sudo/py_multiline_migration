"""Check that R's common shift across perils comes from its seed (BUG-007), not from the model.

    python validation/parity/check_r_seed_effect.py <sample_folder> --peril "AXA France/Terrorism" [--peril ...]
                                        --years 2027,2028,2031

R calls set.seed(Target.year) before every peril, so all the perils of a run draw the same
random numbers and their Monte Carlo errors go in the same direction. For each peril and
each target year (the seed of R, nothing else changed), this tool runs R and compares its
full-simulation mean annual loss with the exact mean of the model:

    exact mean = sum over the LoBs of lambda (1 - miss factor) E[min(X, PML)]

(frequency and severity from the Python calibration, identical to R's; E[min(X, PML)] by
numerical integration of the quantile function). z = (R mean - exact) / (R sd / sqrt(years)).
If the shift is a seed effect, its sign changes with the target year.

Output: <o_py_multiline_migration>/seed_check/<timestamp>/ (R runs and seed_check.csv), a new
folder: nothing is overwritten or deleted. Result of 2026-12-22 in validation/docs/r_bugs.md (BUG-007).
"""

import argparse
import math
import sys
import warnings
from datetime import datetime
from pathlib import Path

import pandas as pd
from scipy import integrate

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # validation/: folders of the repository
import paths  # noqa: E402
ROOT = paths.REPO_DIR
import compare_end_to_end_with_r as e2e  # noqa: E402
import compare_sample_with_r as sample  # noqa: E402
from multiline.common.issues import IssueLog  # noqa: E402
from multiline.inputs.parameters import read_parameters_workbook  # noqa: E402
from multiline.inputs.reading import load_peril  # noqa: E402
from multiline.severity.fitting import calibrate_peril  # noqa: E402

OUTPUT_ROOT = paths.OUTPUT_ROOT / "seed_check"


def exact_mean(source, folder):
    """Exact mean annual loss of the peril (all LoBs, losses capped at the PML)."""
    peril, _ = load_peril(source / folder, source)
    calibration = calibrate_peril(peril, IssueLog())
    total = 0.0
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", integrate.IntegrationWarning)   # flat parts at the PML cap
        for name, lob in peril.lobs.items():
            severity = calibration.lobs[name].severity
            capped, _ = integrate.quad(lambda u: min(float(severity.quantile(u)), lob.pml), 0, 1, limit=500,
                                       points=[0.9, 0.99, 0.999, 0.9999])
            total += calibration.lobs[name].frequency.mean * capped
    return total


def r_mean_and_sd(r_out):
    """Mean and standard deviation of R's full-simulation annual total (R writes them in millions)."""
    path = next((r_out / "3.Reporting").glob("*Catfile downsizing step - AEP check.csv"))
    table, decimal = e2e.read_table(path)
    value = lambda label: e2e.number(table[table["RP"] == label].iloc[0]["Total_Loss_AEP"], decimal) * 1e6
    return value("PP_mean"), value("PP_sd")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="sample input folder (Python format)")
    parser.add_argument("--peril", action="append", required=True, help="peril folder, e.g. 'AXA France/Marine'")
    parser.add_argument("--years", required=True, help="target years (R seeds), comma separated")
    args = parser.parse_args(argv)
    source = args.folder.resolve()
    years = [int(y) for y in args.years.split(",")]
    run_values, peril_rows = read_parameters_workbook(source / sample.PARAMETERS_FILE)
    rows_by_folder = {r[sample.FOLDER_KEY]: r for _, r in peril_rows}
    unknown = [p for p in args.peril if p not in rows_by_folder]
    if unknown:
        parser.error(f"unknown peril folder: {unknown}")
    out = OUTPUT_ROOT / f"{datetime.now():%Y%m%d_%H%M%S}"
    out.mkdir(parents=True)               # new folder: nothing is ever overwritten or deleted
    simulated_years = int(run_values["simulated_years"])
    result = []
    for folder in args.peril:
        exact = exact_mean(source, folder)
        for year in years:
            row = dict(rows_by_folder[folder], target_year=year)
            slug = folder.replace("/", "_").replace(" ", "_") + f"_{year}"
            legacy = sample.write_r_inputs(source / folder, row, run_values, out / slug / "inputs" / slug)
            ok, seconds, r_out = sample.run_r(legacy, out / slug)
            if not ok:
                print(f"{folder:28} {year}  R run failed (log: {out / slug / 'run.log'})")
                continue
            mean, sd = r_mean_and_sd(r_out)
            z = (mean - exact) / (sd / math.sqrt(simulated_years))
            result.append({"peril": folder, "target year (R seed)": year, "exact mean": exact, "R mean": mean,
                           "relative gap": mean / exact - 1, "z R vs exact": z})
            print(f"{folder:28} {year}  z = {z:+.2f}  ({seconds:.0f} s)", flush=True)
    table = pd.DataFrame(result)
    table.to_csv(out / "seed_check.csv", index=False)
    if not table.empty:
        summary = table.groupby("target year (R seed)")["z R vs exact"].agg(
            mean="mean", perils="count", above=lambda s: int((s > 0).sum()))
        print(summary.to_string())
    print(f"Result: {out / 'seed_check.csv'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
