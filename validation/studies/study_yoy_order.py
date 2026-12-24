"""One-off study of the order effect of the year-on-year steps (tool/docs/yoy.md, decision of 2026-12-22).

    python validation/studies/study_yoy_order.py <N input folder with a previous year folder> [--years N]

For every peril with a previous year, the steps are run twice from the same N-1 and N inputs: in the
order of the tool (2 frequency, 3 miss factors, 4 PML, 5 threshold, 6 scenarios, 7 laws,
8 correlations) and in the reverse order (8 down to 2); steps 0b, 0c, 1 and 9 keep their place. The
effect of a group of inputs depends on the order when the groups interact (e.g. a frequency change
on a LoB whose severity also changes); the sum of the effects does not (N - N-1 recomputed).

Output: ../o_<repo>/yoy_validation/order_study_<timestamp>.xlsx: per peril and step, effect on the
total STEC (and mean, AEP 200) in both orders, difference, difference / total change; a summary.
The N folder is only read; nothing else is written.
"""

import argparse
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # validation/: folders of the repository
import paths  # noqa: E402
REPO = paths.REPO_DIR
from multiline.common.issues import IssueLog  # noqa: E402
from multiline.inputs.reading import find_peril_dirs, load_perils, read_parameters, read_run_settings  # noqa: E402
from multiline.simulation.losses import TOTAL  # noqa: E402
from multiline.yoy.previous_year import load_previous_year  # noqa: E402
from multiline.yoy.steps import STEPS, YoyError, run_yoy  # noqa: E402

OUTPUT_ROOT = paths.OUTPUT_ROOT / "yoy_validation"
REVERSE = STEPS[:3] + tuple(reversed(STEPS[3:-1])) + STEPS[-1:]
INDICATORS = {"stec": "STEC", "mean": "mean annual loss", "aep_200": "AEP 200"}


def study(inputs_dir, years=None):
    """(rows per peril and step, rows per peril) of the study."""
    inputs_dir = Path(inputs_dir).resolve()
    log = IssueLog()
    workbook = read_parameters(inputs_dir, log)
    settings = read_run_settings(inputs_dir, log, workbook)
    if settings is None or settings.previous_year_inputs is None:
        raise SystemExit("the Run sheet of the N folder gives no previous year input folder")
    perils = load_perils(inputs_dir, find_peril_dirs(inputs_dir), settings, workbook, log)
    previous_year = load_previous_year(settings, perils, inputs_dir)
    simulated = years or settings.simulated_years
    catfile = min(settings.catfile_years, simulated)
    rows, totals = [], []
    for name, matched in previous_year.perils.items():
        peril = perils[name][0]
        results = {}
        for label, order in (("tool", STEPS), ("reverse", REVERSE)):
            try:
                results[label] = run_yoy(matched, peril, (simulated, catfile), (simulated, catfile), None,
                                         IssueLog(), order=order)
            except YoyError as error:
                results[label] = error
        if any(isinstance(r, YoyError) for r in results.values()):
            totals.append({"peril": name, "status": "not done: " + "; ".join(
                f"{k}: {r}" for k, r in results.items() if isinstance(r, YoyError))})
            continue
        effects = {label: {indicator: dict(result.effects(TOTAL, indicator)) for indicator in INDICATORS}
                   for label, result in results.items()}
        start = results["tool"].step("0b").value(TOTAL, "stec")
        change = results["tool"].steps[-1].value(TOTAL, "stec") - start
        worst = 0.0
        for step in STEPS[1:]:
            row = {"peril": name, "step": step.id, "name": step.name,
                   "computed (tool order)": results["tool"].step(step.id).computed}
            for indicator, title in INDICATORS.items():
                a, b = effects["tool"][indicator][step.id], effects["reverse"][indicator][step.id]
                row[f"{title}: tool order"] = a
                row[f"{title}: reverse order"] = b
                row[f"{title}: difference"] = b - a
            difference = row["STEC: difference"]
            row["STEC difference / |N - N-1|"] = difference / abs(change) if change else None
            row["STEC difference / N-1 STEC"] = difference / start if start else None
            worst = max(worst, abs(difference))
            rows.append(row)
        reverse_sum = sum(effects["reverse"]["stec"].values())
        totals.append({"peril": name, "status": "done", "N-1 recomputed STEC": start, "N - N-1 STEC": change,
                       "sum of the effects, tool order": sum(effects["tool"]["stec"].values()),
                       "sum of the effects, reverse order": reverse_sum,
                       "largest |difference| of a step": worst,
                       "largest |difference| / |N - N-1|": worst / abs(change) if change else None,
                       "largest |difference| / N-1 STEC": worst / start if start else None,
                       "steps with a difference": " ".join(r["step"] for r in rows if r["peril"] == name
                                                           and abs(r["STEC: difference"]) > 1e-9 * max(start, 1))})
    return rows, totals


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("inputs", type=Path, help="N input folder whose Run sheet gives the previous year folder")
    parser.add_argument("--years", type=int, help="simulated years (default: those of the Run sheet)")
    args = parser.parse_args(argv)
    rows, totals = study(args.inputs, args.years)
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_ROOT / f"order_study_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    notes = pd.DataFrame({"note": [
        f"Input folder: {Path(args.inputs).resolve()}",
        "Tool order: 0b 0c 1 2 3 4 5 6 7 8 9; reverse order: 0b 0c 1 8 7 6 5 4 3 2 9.",
        "Effect of a step = figure after the step - figure before it, on the catfile of the step (total).",
        "Both orders use the same random numbers (those of the N peril): the differences are order effects, "
        "not Monte Carlo noise; steps 1, 8 and 9 move the correlated draws of the other LoBs.",
        "The sum of the effects is the same in both orders (N - N-1 recomputed).",
    ]})
    with pd.ExcelWriter(path) as writer:
        notes.to_excel(writer, sheet_name="Read me", index=False)
        pd.DataFrame(totals).to_excel(writer, sheet_name="Perils", index=False)
        pd.DataFrame(rows).to_excel(writer, sheet_name="Steps", index=False)
    frame = pd.DataFrame(totals)
    done = frame[frame["status"] == "done"] if "status" in frame else frame
    print(f"{len(done)} peril(s) studied, {len(frame) - len(done)} not done: {path}")
    if len(done):
        print(done[["peril", "N - N-1 STEC", "largest |difference| / |N - N-1|", "steps with a difference"]]
              .to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
