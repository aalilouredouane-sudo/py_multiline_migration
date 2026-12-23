"""Freeze the event years of the full-size R simulations (tests SIM-001 and BUG-007).

Reads the full-size catfiles written by the R reference runs (validation/parity/run_r_reference.py,
outside the repository) and writes tests/data/r_reference/simulation/event_years.csv:

  * one row per peril: simulated years, events, years with at least one event, mean
    and variance of the number of events per year;
  * one row per pair of perils of the same run: years with an event in both perils and
    correlation of their numbers of events per year (R uses the same seed, the target
    year, for every peril).

Usage:
    python3 validation/parity/extract_r_event_years.py
"""

import itertools
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # validation/: folders of the repository
import paths  # noqa: E402
REPO_DIR = paths.REPO_DIR
R_OUTPUT_ROOT = paths.OUTPUT_ROOT / "r_reference" / "calibration"
OUTPUT = paths.REFERENCE_DIR / "simulation" / "event_years.csv"
SIMULATED_YEARS = 1_000_000      # simulation_size of the R test runs (tests/data/generate_test_inputs.py)


def event_counts(catfile):
    years = pd.read_csv(catfile, usecols=["Year"])["Year"].to_numpy().astype(np.int64)
    return np.bincount(years, minlength=SIMULATED_YEARS + 1)[1:]


def main():
    rows = []
    for case_dir in sorted(path for path in R_OUTPUT_ROOT.iterdir() if path.is_dir()):
        counts = {}
        for catfile in sorted(case_dir.glob("outputs/*/Central/Outputs/3.Reporting/*_fullsize_catfile.csv")):
            peril = catfile.parts[-5]
            counts[peril] = event_counts(catfile)
            values = counts[peril]
            rows.append({"case": case_dir.name, "peril": peril, "other_peril": "", "years": len(values),
                         "events": int(values.sum()), "years_with_events": int((values > 0).sum()),
                         "other_years_with_events": "", "years_with_events_in_both": "",
                         "mean_events": values.mean(), "variance_events": values.var(ddof=1),
                         "count_correlation": ""})
            print(f"{case_dir.name}/{peril}: {values.sum():,} events")
        for first, second in itertools.combinations(sorted(counts), 2):
            a, b = counts[first], counts[second]
            rows.append({"case": case_dir.name, "peril": first, "other_peril": second, "years": len(a),
                         "events": "", "years_with_events": int((a > 0).sum()),
                         "other_years_with_events": int((b > 0).sum()),
                         "years_with_events_in_both": int(((a > 0) & (b > 0)).sum()),
                         "mean_events": "", "variance_events": "",
                         "count_correlation": float(np.corrcoef(a, b)[0, 1])})
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(OUTPUT, index=False)
    print(f"Written {OUTPUT}")


if __name__ == "__main__":
    main()
