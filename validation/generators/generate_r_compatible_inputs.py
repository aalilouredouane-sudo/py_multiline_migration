"""Generate a sample input folder that both the R tool and the Python tool can run (no year-on-year).

    python validation/generators/generate_r_compatible_inputs.py <new_input_folder> [--seed N]

Same layout and building blocks as validation/generators/generate_sample_inputs.py (entities, LoB names,
scenarios, custom tables, one-factor correlation, CSV styles), restricted to what the R
tool handles, so that every peril can be compared with R (validation/parity/compare_sample_with_r.py):

  * a peril is either all scenario LoBs or all custom LoBs: R fails on a peril mixing both
    (BUG-006); the perils given in CUSTOM_PERILS are all custom, the others all scenario;
  * only perils R knows (R maps the others to "Other"): no Cyber, no Liability;
  * no Pareto Right Truncated (kept in Python for compatibility only, one free parameter);
  * catfile of 50,000 years (R assumes 50,000 years for its STEC, BUG-009);
  * the LoBs are listed in the same order in every file (R reads Distributions_LoB.csv by
    row position, BUG-001);
  * scenario return periods feasible (R's GPD gives losses below the threshold otherwise,
    BUG-003), as in the other generator.

Content, drawn from a fixed seed (same folder at every call): 6 entities with 1 to 6
perils each, 1 to 20 LoBs per peril (the extremes are always present), Poisson or Negative
Binomial frequency, Lognormal, Weibull or Generalized Pareto scenario LoBs, miss factors 0
to 0.75.

The folder must not exist: the tool never overwrites or deletes anything.
"""

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # validation/: folders of the repository
import paths  # noqa: E402
import generate_sample_inputs as base  # noqa: E402
from multiline.frequency.laws import peril_frequency  # noqa: E402
from multiline.inputs.parameters import FOLDER_KEY, PARAMETERS_FILE, build_parameters_workbook  # noqa: E402

DEFAULT_SEED = 20261223
R_PERILS = {name: lines for name, lines in base.PERILS.items() if name not in ("Cyber", "Liability")}
PERIL_COUNTS = (6, 1)                 # forced for the first two entities, the others drawn in 1..6
LOB_COUNTS = (20, 1)                  # forced for the first two perils of the run, the others drawn in 1..20
CUSTOM_PERILS = (3, 8)                # index in the run of the all-custom perils (at least 2 LoBs each)
CATFILE_YEARS = 50_000                # BUG-009


def write_peril(folder, rng, peril, n_lobs, frequency, scale, style, all_custom):
    """One peril folder: all scenario LoBs, or all custom LoBs (never both, BUG-006)."""
    folder.mkdir(parents=True)
    names = base.lob_names(rng, peril, n_lobs)
    lobs = {name: (base.custom_lob(rng, scale) if all_custom else base.scenario_lob(rng, frequency, scale))
            for name in names}
    corr = base.correlation(rng, n_lobs)
    base.write_csv(folder / "Multiline_miss_factors.csv", ["LoBName", "MissFactor"],
                   [[n, lobs[n]["miss"]] for n in names], style)
    base.write_csv(folder / "Multiline_severity_correlation_matrix.csv", [""] + names,
                   [[a] + list(corr[i]) for i, a in enumerate(names)], style)
    if all_custom:
        base.write_csv(folder / "Multiline_loss_custom.csv", ["Percentile"] + names,
                       [[p] + [lobs[n]["losses"][i] for n in names] for i, p in enumerate(base.CUSTOM_PERCENTILES)],
                       style)
    else:
        base.write_csv(folder / "Multiline_loss_scenarios.csv",
                       ["LoBName", "Threshold", "RP1", "Loss_RP1", "RP2", "Loss_RP2", "Limit"],
                       [[n, s["threshold"], s["rp1"], s["loss1"], s["rp2"], s["loss2"], s["pml"]]
                        for n, s in lobs.items()], style)
        base.write_csv(folder / "Distributions_LoB.csv", ["LoBName", "Distribution"],
                       [[n, s["law"]] for n, s in lobs.items()], style)
    return {"lobs": n_lobs, "custom": n_lobs if all_custom else 0,
            "laws": ["custom table"] if all_custom else sorted({s["law"] for s in lobs.values()})}


def generate(root, seed=DEFAULT_SEED):
    rng = np.random.default_rng(seed)
    root.mkdir(parents=True)
    rows, summary, peril_index = [], [], 0
    for e, (entity, (zone, currency, scale, style)) in enumerate(base.ENTITIES.items()):
        n_perils = PERIL_COUNTS[e] if e < len(PERIL_COUNTS) else int(rng.integers(1, 7))
        perils = [str(p) for p in rng.choice(list(R_PERILS), size=n_perils, replace=False)]
        for peril in perils:
            all_custom = peril_index in CUSTOM_PERILS
            if peril_index < len(LOB_COUNTS):
                n_lobs = LOB_COUNTS[peril_index]
            else:
                n_lobs = int(rng.integers(2 if all_custom else 1, 21))
            peril_index += 1
            mean = base.nice(float(rng.uniform(0.02, 0.4)))
            variance = mean if rng.random() < 0.6 else base.nice(mean * float(rng.uniform(1.2, 3.0)))
            frequency = peril_frequency(mean, variance)
            info = write_peril(root / entity / peril, rng, peril, n_lobs, frequency, scale, style, all_custom)
            rows.append({FOLDER_KEY: f"{entity}/{peril}", "entity": entity, "peril": peril, "zone": zone,
                         "currency": currency, "amount_unit": "Units", "target_year": base.TARGET_YEAR,
                         "frequency_mean": mean, "frequency_variance": variance,
                         "first_event_id": 1, "last_event_id": 1_000_000})
            summary.append((entity, peril, mean, variance, info))
    run = {"run_name": "sample_r_compatible", "simulated_years": 1_000_000, "catfile_years": CATFILE_YEARS,
           "plots": "Yes", "full_size_catfile": "No"}
    build_parameters_workbook(root / PARAMETERS_FILE, run, rows)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="new input folder (must not exist)")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args(argv)
    root = args.folder.resolve()
    if root.exists():
        print(f"{root} already exists: choose a new folder (nothing is overwritten).")
        return 1
    summary = generate(root, args.seed)
    for entity, peril, mean, variance, info in summary:
        model = "NegBin" if variance > mean else "Poisson"
        print(f"{entity:16} {peril:14} {model:8} mean {mean:<6g} LoBs {info['lobs']:2d} "
              f"(custom {info['custom']}) {', '.join(info['laws'])}")
    lobs = sum(s[4]["lobs"] for s in summary)
    print(f"{len({s[0] for s in summary})} entities, {len(summary)} perils, {lobs} LoBs -> {root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
