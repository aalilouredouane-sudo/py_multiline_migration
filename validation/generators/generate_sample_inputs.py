"""Generate a sample input folder with several entities, perils and LoBs (no year-on-year).

    python validation/generators/generate_sample_inputs.py <new_input_folder> [--seed N]

Layout (input format of the Python tool, one parameters.xlsx for the whole run):

    <folder>/parameters.xlsx                 sheet Run + one row per peril in sheet Perils
    <folder>/<entity>/<peril>/*.csv          one folder per entity x peril

Content, drawn from a fixed seed (same folder at every call):
  * 6 entities, each with 1 to 6 perils (the extremes 1 and 6 are always present);
  * each entity x peril has 1 to 20 LoBs (the extremes 1 and 20 are always present);
  * frequency: Poisson or Negative Binomial (variance above the mean);
  * severity: scenario LoBs with Lognormal, Weibull or Generalized Pareto (heavy tail: no
    upper bound below the PML), one Pareto Right Truncated LoB (warnings CHK-PARETO-RT and
    CAL-SCENARIO-GAP, on purpose) and about 5 % custom percentile tables;
  * miss factors 0 to 0.75; scenario return periods always feasible (RP1 above the
    smallest feasible return period of the LoB);
  * correlation from one common factor (always positive semi-definite);
  * amounts in the currency of the entity; CSV files in the English, French or German
    style of the entity;
  * year-on-year: no previous year input folder.

The folder must not exist: the tool never overwrites or deletes anything.
"""

import argparse
import math
import sys
from pathlib import Path

import numpy as np
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # validation/: folders of the repository
import paths  # noqa: E402
from multiline.frequency.laws import minimum_return_period, peril_frequency, thin  # noqa: E402
from multiline.inputs.parameters import FOLDER_KEY, PARAMETERS_FILE, build_parameters_workbook  # noqa: E402

DEFAULT_SEED = 20261222
TARGET_YEAR = 2027

# entity -> zone, currency, amount scale (1 EUR in the currency), CSV style
ENTITIES = {
    "AXA France": ("France", "EUR - Euro", 1.0, "French"),
    "AXA Germany": ("Germany", "EUR - Euro", 1.0, "German"),
    "AXA UK": ("United Kingdom", "GBP - Pound Sterling", 0.85, "English"),
    "AXA Switzerland": ("Switzerland", "CHF - Swiss Franc", 0.95, "German"),
    "AXA Mexico": ("Mexico", "MXN - Mexican Peso", 20.0, "English"),
    "AXA XL": ("WORLDWIDE", "USD - US Dollar", 1.1, "English"),
}
PERIL_COUNTS = (6, 1)                 # forced for the first two entities, the others drawn in 1..6
LOB_COUNTS = (20, 1)                  # forced for the first two perils of the run, the others drawn in 1..20

# peril -> LoB lines (names are built from these lines and the segments below)
PERILS = {
    "Marine": ["Hull", "Cargo", "PI", "Energy_Offshore", "Yacht", "Ports", "Specie"],
    "Aviation": ["Hull", "Liability", "Airports", "Products", "Space", "General_Aviation"],
    "Construction": ["CAR", "EAR", "Liability", "Plant", "Inherent_Defects", "Surety"],
    "Health": ["Personal_Accident", "Group_Health", "Workers_Comp", "Travel", "Life_Rider"],
    "Liability": ["General", "Products", "Professional", "DO", "Environmental", "Employers"],
    "Cyber": ["First_Party", "Third_Party", "Business_Interruption", "Ransomware", "Data_Breach"],
    "Terrorism": ["Property", "Business_Interruption", "Personal_Accident", "Motor", "Liability"],
    "Conflagration": ["Property_Commercial", "Property_Industrial", "Business_Interruption", "Stock", "Machinery"],
    "Nuclear": ["Property", "Liability", "Business_Interruption", "Transport"],
}
SEGMENTS = ["", "_Retail", "_SME", "_Corporate", "_Large_Risks"]

CSV_STYLES = {"English": (",", "."), "French": (";", ","), "German": (";", ".")}
LAWS = ["Lognormale", "Weibull", "Generalized Pareto"]
PARETO_RT_PERIL = 2                   # one LoB of the third peril of the run uses Pareto Right Truncated
CUSTOM_SHARE = 0.05
CUSTOM_PERCENTILES = np.round(np.linspace(0.0, 1.0, 101), 2)


def nice(x):
    """Round to 2 significant digits (amounts read like inputs typed by a user)."""
    if x <= 0:
        return 0.0
    power = 10 ** (math.floor(math.log10(x)) - 1)
    return float(round(x / power) * power)


def nice_rp(x):
    """Round a return period up to a usual value."""
    for value in (2, 3, 5, 10, 15, 20, 25, 30, 40, 50, 75, 100, 150, 200, 250, 300, 400, 500, 750, 1000, 1500, 2000):
        if value >= x:
            return value
    return math.ceil(x / 500) * 500


def number_text(value, decimal):
    text = str(int(value)) if float(value).is_integer() else repr(float(value))
    return text.replace(".", decimal)


def write_csv(path, header, rows, style):
    sep, dec = CSV_STYLES[style]
    lines = [sep.join(header)]
    lines += [sep.join(v if isinstance(v, str) else number_text(v, dec) for v in row) for row in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def lob_names(rng, peril, count):
    names = [line + segment for segment in SEGMENTS for line in PERILS[peril]]
    chosen = rng.choice(len(names), size=count, replace=False)
    return [peril.replace(" ", "_") + "_" + names[i] for i in sorted(chosen)]


def scenario_lob(rng, frequency, scale):
    """Scenario of one LoB: feasible return periods, increasing losses, PML above loss RP2."""
    miss = float(rng.choice([0.0, 0.0, 0.1, 0.25, 0.5, 0.75]))
    rp_min = minimum_return_period(thin(frequency, miss))
    rp1 = nice_rp(rp_min * rng.uniform(1.3, 3.0))
    rp2 = nice_rp(rp1 * rng.uniform(3.0, 10.0))
    threshold = nice(scale * 10 ** rng.uniform(5.3, 6.3))
    loss1 = nice(threshold * rng.uniform(2.5, 12.0))
    law = str(rng.choice(LAWS))
    if law == "Generalized Pareto":
        # excess loss ratio above the exponential one: shape > 0, no upper bound below the PML
        lob_mean = thin(frequency, miss).mean
        tail = [-math.log(-math.log(1.0 - 1.0 / rp) / lob_mean) for rp in (rp1, rp2)]
        loss2 = nice(threshold + (loss1 - threshold) * tail[1] / tail[0] * rng.uniform(1.5, 2.5))
    else:
        loss2 = nice(loss1 * rng.uniform(2.0, 6.0))
    pml = nice(loss2 * rng.uniform(2.0, 8.0))
    return {"miss": miss, "threshold": threshold, "rp1": rp1, "loss1": loss1, "rp2": rp2, "loss2": loss2,
            "pml": pml, "law": law}


def custom_lob(rng, scale):
    """Percentile table of a lognormal loss above a threshold, capped at the PML."""
    threshold = scale * 10 ** rng.uniform(5.3, 6.0)
    median = threshold * rng.uniform(1.5, 4.0)
    sigma = rng.uniform(0.8, 1.6)
    pml = nice(median * math.exp(3.5 * sigma))
    p = np.clip(CUSTOM_PERCENTILES, 0.0, 0.9999)
    losses = np.minimum(threshold + stats.lognorm.ppf(p, s=sigma, scale=median), pml)
    return {"miss": float(rng.choice([0.0, 0.1, 0.25])), "losses": np.round(losses, 0)}


def correlation(rng, n):
    """One-factor correlation: rho_ij = b_i b_j, rounded to 2 decimals (positive definite)."""
    b = rng.uniform(0.2, 0.9, size=n)
    m = np.round(np.outer(b, b), 2)
    np.fill_diagonal(m, 1.0)
    assert np.linalg.eigvalsh(m).min() > 0.05
    return m


def write_peril(folder, rng, peril, n_lobs, frequency, scale, style, pareto_rt=False):
    folder.mkdir(parents=True)
    names = lob_names(rng, peril, n_lobs)
    scenarios, custom = {}, {}
    for name in names:
        if n_lobs > 1 and rng.random() < CUSTOM_SHARE:
            custom[name] = custom_lob(rng, scale)
        else:
            scenarios[name] = scenario_lob(rng, frequency, scale)
    if pareto_rt and scenarios:
        scenarios[next(iter(scenarios))]["law"] = "Pareto Right Truncated"
    lobs = {**scenarios, **custom}
    corr = correlation(rng, n_lobs)
    write_csv(folder / "Multiline_miss_factors.csv", ["LoBName", "MissFactor"],
              [[n, lobs[n]["miss"]] for n in names], style)
    write_csv(folder / "Multiline_severity_correlation_matrix.csv", [""] + names,
              [[a] + list(corr[i]) for i, a in enumerate(names)], style)
    if scenarios:
        write_csv(folder / "Multiline_loss_scenarios.csv",
                  ["LoBName", "Threshold", "RP1", "Loss_RP1", "RP2", "Loss_RP2", "Limit"],
                  [[n, s["threshold"], s["rp1"], s["loss1"], s["rp2"], s["loss2"], s["pml"]]
                   for n, s in scenarios.items()], style)
        write_csv(folder / "Distributions_LoB.csv", ["LoBName", "Distribution"],
                  [[n, s["law"]] for n, s in scenarios.items()], style)
    if custom:
        write_csv(folder / "Multiline_loss_custom.csv", ["Percentile"] + list(custom),
                  [[p] + [c["losses"][i] for c in custom.values()] for i, p in enumerate(CUSTOM_PERCENTILES)], style)
    return {"lobs": n_lobs, "custom": len(custom),
            "laws": sorted({s["law"] for s in scenarios.values()})}


def generate(root, seed=DEFAULT_SEED):
    rng = np.random.default_rng(seed)
    root.mkdir(parents=True)
    rows, summary, peril_index = [], [], 0
    for e, (entity, (zone, currency, scale, style)) in enumerate(ENTITIES.items()):
        n_perils = PERIL_COUNTS[e] if e < len(PERIL_COUNTS) else int(rng.integers(1, 7))
        perils = [str(p) for p in rng.choice(list(PERILS), size=n_perils, replace=False)]
        for peril in perils:
            n_lobs = LOB_COUNTS[peril_index] if peril_index < len(LOB_COUNTS) else int(rng.integers(1, 21))
            peril_index += 1
            mean = nice(float(rng.uniform(0.02, 0.4)))
            variance = mean if rng.random() < 0.6 else nice(mean * float(rng.uniform(1.2, 3.0)))
            frequency = peril_frequency(mean, variance)
            info = write_peril(root / entity / peril, rng, peril, n_lobs, frequency, scale, style,
                               pareto_rt=peril_index - 1 == PARETO_RT_PERIL)
            rows.append({FOLDER_KEY: f"{entity}/{peril}", "entity": entity, "peril": peril, "zone": zone,
                         "currency": currency, "amount_unit": "Units", "target_year": TARGET_YEAR,
                         "frequency_mean": mean, "frequency_variance": variance,
                         "first_event_id": 1, "last_event_id": 1_000_000})
            summary.append((entity, peril, mean, variance, info))
    run = {"run_name": "sample_entities", "simulated_years": 1_000_000, "catfile_years": 50_000,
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
