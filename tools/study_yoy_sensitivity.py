"""Sensitivity study of the year-on-year analysis: one input scaled by a range of factors.

    python tools/study_yoy_sensitivity.py <N input folder> [--perils P ...] [--years N] [--workers N]

For every peril of the folder (or those given) and every kind of input, N-1 = the peril as it is and
N = the same peril with that input of every LoB scaled by a factor (0.8 to 1.25); the year-on-year
steps are run in memory (no file written but the report). What is checked, per peril and kind:

  * factor 1: nothing switched, every effect exactly 0;
  * the change appears at its step only (the other steps have no effect), or is reported as not
    valid when the N inputs cannot be calibrated (e.g. a threshold above the loss at RP1);
  * the effect on the total mean and STEC as a function of the factor: monotone (a reversal
    smaller than the noise of the catfile selection, 0.2 % of the N-1 figure, is tolerated) and,
    where the direction is known in advance, of the expected sign (on the mean and the AEP 200; the STEC, AEP 200 - mean, can move against both):
        PML              mean and AEP 200 do not decrease (losses capped higher)
        Loss_RP2         AEP 200 up when every RP1 is below 200 years, down when every RP1 is above
                         (the fitted curve turns around the point at RP1)
        Loss_RP1         AEP 200 up when every RP2 is above 200 years (the curve turns around RP2)
        custom table     peril of custom LoBs only: every figure x factor (losses x factor, same
                         random numbers, same catfile years); in a mixed peril, reported only
        hit probability  peril of custom LoBs only: the mean of each LoB increases (more events hit);
                         in a mixed peril the catfile figures of a LoB carry the noise of the
                         selection of the catfile years on the total (checked on the full
                         simulation once: AXA Mexico/Aviation, see the report)
        correlation      total AEP 200 and STEC increase (less diversification), off-diagonal x factor
        all amounts      every figure x factor (threshold, losses, PML, tables: change of unit)
    A non-monotone curve beyond the noise is a WARNING, an expected direction not followed or an
    exact check failed a PROBLEM.
    frequency, threshold and the hit probability of fitted LoBs have no direction
    known in advance: the severity is recalibrated so that the scenarios hold with the new
    frequency (docs/yoy.md); their effect is reported.

Output: ../o_<repo>/grand_test_yoy/sensitivity_<timestamp>.xlsx (Read me, Checks, Effects,
Timings). Exit code 1 when a check fails.
"""

import argparse
import math
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from multiline.inputs import load_perils, read_parameters, read_run_settings  # noqa: E402
from multiline.issues import IssueLog  # noqa: E402
from multiline.pipeline import find_peril_dirs  # noqa: E402
from multiline.simulation import TOTAL  # noqa: E402
from multiline.yoy import YoyError, run_yoy  # noqa: E402
from multiline.yoy_inputs import PreviousYearPeril  # noqa: E402

OUTPUT_ROOT = REPO.parent / f"o_{REPO.name}" / "grand_test_yoy"
FACTORS = (0.8, 0.9, 0.95, 1.0, 1.05, 1.1, 1.25)
NOISE = 0.002                 # tolerated reversal, relative to the N-1 figure (catfile selection)
SCALE_TOLERANCE = 1e-6        # relative, figures x factor (all amounts, custom tables)
# kind -> (step, expected direction of the total mean, AEP 200, STEC; None: not known in advance).
# The STEC is AEP 200 - mean: it can move against both (e.g. a higher PML far above the 200-year
# loss raises the mean, not the AEP 200, and lowers the STEC).
KINDS = {
    "frequency": ("2", None, None, None),
    "hit probability": ("3", None, None, None),
    "PML": ("4", "up", "up", None),
    "threshold": ("5", None, None, None),
    "Loss_RP1": ("6", None, None, None),
    "Loss_RP2": ("6", None, None, None),
    "custom table": ("6", "up", "up", None),
    "correlation": ("8", None, "up", "up"),
    "all amounts": (None, "up", "up", "up"),
}
INDICATORS = ("mean", "aep_200", "stec")


def modified(peril, kind, f):
    """N inputs: the peril with one input of every LoB scaled by f; None when the kind does not apply."""
    fitted = [n for n, lob in peril.lobs.items() if not lob.is_custom]
    custom = [n for n, lob in peril.lobs.items() if lob.is_custom]
    if (kind == "correlation" and len(peril.lobs) < 2 or kind == "custom table" and not custom
            or kind in ("PML", "threshold", "Loss_RP1", "Loss_RP2") and not fitted):
        return None                   # the kind does not apply to this peril
    if f == 1.0:
        return peril                  # N = N-1 exactly (1 - (1 - mf) x 1 is not always mf in floating point)
    lobs = dict(peril.lobs)
    if kind == "frequency":
        p = peril.parameters
        return replace(peril, parameters=replace(p, frequency_mean=p.frequency_mean * f,
                                                 frequency_variance=p.frequency_variance * f))
    if kind == "hit probability":
        for n, lob in lobs.items():
            lobs[n] = replace(lob, miss_factor=1.0 - (1.0 - lob.miss_factor) * f)
        if any(not 0.0 <= lob.miss_factor < 1.0 for lob in lobs.values()):
            return "miss factor outside [0, 1)"
    elif kind == "correlation":
        if len(lobs) < 2:
            return None
        values = peril.correlation.to_numpy(dtype=float) * f
        np.fill_diagonal(values, 1.0)
        matrix = pd.DataFrame(values, index=peril.correlation.index, columns=peril.correlation.columns)
        if float(np.linalg.eigvalsh(matrix.to_numpy(dtype=float)).min()) < -1e-10 or (matrix.abs() > 1).any().any():
            return "correlation matrix not valid"
        return replace(peril, correlation=matrix)
    elif kind == "custom table":
        if not custom:
            return None
        for n in custom:
            lobs[n] = replace(lobs[n], custom_losses=np.asarray(lobs[n].custom_losses, float) * f)
    elif kind == "all amounts":
        for n in custom:
            lobs[n] = replace(lobs[n], custom_losses=np.asarray(lobs[n].custom_losses, float) * f)
        for n in fitted:
            s = lobs[n].scenario
            lobs[n] = replace(lobs[n], scenario=replace(s, threshold=s.threshold * f, loss_1=s.loss_1 * f,
                                                        loss_2=s.loss_2 * f, pml=s.pml * f))
    else:
        if not fitted:
            return None
        field = {"PML": "pml", "threshold": "threshold", "Loss_RP1": "loss_1", "Loss_RP2": "loss_2"}[kind]
        for n in fitted:
            s = lobs[n].scenario
            lobs[n] = replace(lobs[n], scenario=replace(s, **{field: getattr(s, field) * f}))
    return replace(peril, lobs=lobs)


def run_peril(args):
    """Rows (one per kind and factor) of one peril."""
    name, peril, years = args
    rows = []
    for kind in KINDS:
        for f in FACTORS:
            current = modified(peril, kind, f)
            row = {"peril": name, "kind": kind, "factor": f, "LoBs": len(peril.lobs),
                   "custom LoBs": sum(lob.is_custom for lob in peril.lobs.values())}
            if current is None:
                continue
            if isinstance(current, str):
                rows.append({**row, "status": f"not valid: {current}"})
                continue
            previous = PreviousYearPeril(name, peril, {}, 1.0, years[0], years[1])
            started = time.perf_counter()
            try:
                result = run_yoy(previous, current, years, years, None, IssueLog())
            except YoyError as error:
                rows.append({**row, "status": f"not valid: {error}", "seconds": time.perf_counter() - started})
                continue
            first, last = result.steps[0], result.steps[-1]
            effects = {s: e for s, e in result.effects(TOTAL, "stec")}
            computed = [s.step.id for s in result.steps if s.computed]
            row.update(status="ok", seconds=result.seconds, steps_computed=" ".join(computed),
                       steps_with_effect=" ".join(s for s, e in effects.items() if e != 0.0))
            for indicator in ("mean", "aep_200", "stec"):
                row[f"N-1 {indicator}"] = first.value(TOTAL, indicator)
                row[f"N {indicator}"] = last.value(TOTAL, indicator)
            ratios = []
            for column in last.figures:
                if column == TOTAL:
                    continue
                lob = peril.lobs[column]
                ratios.append((column, lob.is_custom, first.value(column, "mean"), last.value(column, "mean"),
                               first.value(column, "stec"), last.value(column, "stec")))
            row["lobs"] = ratios
            rows.append(row)
    return rows


def expected(kind, rps):
    """(step, mean, stec) expected directions; rps: [(RP1, RP2)] of the fitted LoBs of the peril.

    A fitted law goes through both scenario points: raising the loss at RP2 turns the curve around
    the point at RP1 (quantiles beyond RP1 up, below RP1 down); raising the loss at RP1 turns it
    around RP2. The STEC is driven by the quantile at 200 years."""
    step, *wanted = KINDS[kind]
    if kind == "Loss_RP2" and rps:
        wanted[1] = "up" if all(rp1 < 200 for rp1, _ in rps) else "down" if all(rp1 > 200 for rp1, _ in rps) else None
    if kind == "Loss_RP1" and rps:
        wanted[1] = "up" if all(rp2 > 200 for _, rp2 in rps) else None
    return step, dict(zip(INDICATORS, wanted))


def checks(effects, rps):
    """Rows of the Checks sheet: one per peril and kind (rps: {peril: [(RP1, RP2)] of its fitted LoBs})."""
    out = []
    for (peril, kind), group in effects.groupby(["peril", "kind"], sort=False):
        step, wanted = expected(kind, rps.get(peril, []))
        warnings = []
        ok = group[group["status"] == "ok"].sort_values("factor")
        problems, notes = [], []
        one = ok[ok["factor"] == 1.0]
        if len(one) and (one["steps_computed"].iloc[0] != "0b" or one["steps_with_effect"].iloc[0]):
            problems.append("factor 1: a step computed or an effect")
        for _, r in ok.iterrows():
            if r["factor"] == 1.0 or not r["steps_with_effect"]:
                continue
            others = [s for s in r["steps_with_effect"].split() if s not in (step,) and step is not None]
            if step is not None and others:
                notes.append(f"x{r['factor']}: effect also at step(s) {' '.join(others)} (deferral)")
        for indicator, want in wanted.items():
            if len(ok) < 2:
                continue
            base = ok["N-1 " + indicator].iloc[0]
            values = ok["N " + indicator].to_numpy()
            steps = np.diff(values) / max(abs(base), 1.0)
            if (steps > NOISE).any() and (steps < -NOISE).any():
                warnings.append(f"{indicator} not monotone (largest reversal "
                                f"{min(abs(steps[steps > 0]).max(), abs(steps[steps < 0]).max()):.2%} of N-1)")
            direction = "up" if values[-1] > values[0] else "down"
            notes.append(f"{indicator}: {direction} ({values[0] / base - 1:+.2%} at x{ok['factor'].iloc[0]}, "
                         f"{values[-1] / base - 1:+.2%} at x{ok['factor'].iloc[-1]})")
            if want is not None:
                notes.append(f"{indicator} expected {want}")
            if want == "up" and values[-1] < values[0] or want == "down" and values[-1] > values[0]:
                problems.append(f"{indicator} goes {direction}, expected {want}")
            elif want == "up" and (steps < -NOISE).any() or want == "down" and (steps > NOISE).any():
                warnings.append(f"{indicator}: a step against the expected direction beyond the noise")
        for _, r in ok.iterrows():
            f = r["factor"]
            for column, is_custom, m0, m1, s0, s1 in r["lobs"]:
                # x factor exactly when every amount of the peril is scaled (same catfile years
                # selected); a custom LoB of a mixed peril carries the noise of the selection
                exact = kind == "all amounts" or (kind == "custom table" and r["custom LoBs"] == r["LoBs"])
                if exact:
                    for label, a, b in (("mean", m0, m1), ("stec", s0, s1)):
                        gap = abs(b - a * f) / max(abs(a * f), 1.0)
                        if gap > SCALE_TOLERANCE:
                            problems.append(f"x{f} {column} {label}: {b:,.0f} instead of {a * f:,.0f} ({gap:.1e})")
                # the catfile years are selected on the total: in a mixed peril the figures of a
                # LoB carry the noise of that selection (docs/limitations.md), only checked when
                # every LoB is custom
                if (kind == "hit probability" and is_custom and r["custom LoBs"] == r["LoBs"] and f != 1.0
                        and (m1 - m0) * (f - 1.0) < 0):
                    problems.append(f"x{f} {column}: custom LoB mean moves against the hit probability")
            if kind == "all amounts" or (kind == "custom table" and r["custom LoBs"] == r["LoBs"]):
                for indicator in ("mean", "aep_200", "stec"):
                    a, b = r["N-1 " + indicator], r["N " + indicator]
                    gap = abs(b - a * f) / max(abs(a * f), 1.0)
                    if gap > SCALE_TOLERANCE:
                        problems.append(f"x{f} total {indicator}: gap {gap:.1e} to x factor")
        invalid = group[group["status"] != "ok"]
        if len(invalid):
            notes.append("not valid at x" + ", x".join(f"{f:g}" for f in invalid["factor"]))
        out.append({"peril": peril, "kind": kind, "step": step or "4-6", "LoBs": group["LoBs"].iloc[0],
                    "custom LoBs": group["custom LoBs"].iloc[0], "factors run": len(ok),
                    "status": "PROBLEM" if problems else "WARNING" if warnings else "OK",
                    "problems": "; ".join(problems[:5] + warnings),
                    "observed": "; ".join(notes)})
    return pd.DataFrame(out)


README = [
    ("Purpose", "Sensitivity of the year-on-year analysis: N-1 = the peril as it is, N = one input of every LoB "
                "x factor; the effect must appear at its step, vary monotonically with the factor, and go in "
                "the expected direction where it is known in advance."),
    ("Factors", ", ".join(f"{f:g}" for f in FACTORS)),
    ("Tolerances", f"reversal of a monotone curve up to {NOISE:.1%} of the N-1 figure (catfile selection); "
                   f"figures x factor within {SCALE_TOLERANCE:g} relative"),
    ("Kinds", "; ".join(f"{k}: step {v[0] or '4 to 6'}" for k, v in KINDS.items())),
    ("No direction known", "frequency, threshold, Loss_RP1, hit probability of fitted LoBs: the severity is "
                           "recalibrated so that the scenarios hold with the new frequency"),
]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--perils", nargs="*", default=None)
    parser.add_argument("--years", type=int, default=None, help="simulated years (default: Run sheet)")
    parser.add_argument("--workers", type=int, default=None)
    args = parser.parse_args(argv)
    folder = args.folder.resolve()
    log = IssueLog()
    workbook = read_parameters(folder, log)
    settings = read_run_settings(folder, log, workbook)
    perils = load_perils(folder, find_peril_dirs(folder), settings, workbook, log)
    simulated = args.years or settings.simulated_years
    years = (simulated, min(settings.catfile_years, simulated))
    tasks = [(name, peril, years) for name, (peril, peril_log) in perils.items()
             if peril is not None and not peril_log.has_errors and (not args.perils or name in args.perils)]
    started = time.perf_counter()
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        rows = [row for result in pool.map(run_peril, tasks) for row in result]
    seconds = time.perf_counter() - started
    effects = pd.DataFrame(rows)
    rps = {name: [(lob.scenario.return_period_1, lob.scenario.return_period_2)
                  for lob in peril.lobs.values() if not lob.is_custom] for name, peril, _ in tasks}
    table = checks(effects, rps)
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_ROOT / f"sensitivity_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    timings = effects[effects["status"] == "ok"].groupby("peril").agg(
        LoBs=("LoBs", "first"), runs=("seconds", "size"), seconds_total=("seconds", "sum"),
        seconds_mean=("seconds", "mean"), seconds_max=("seconds", "max")).reset_index()
    with pd.ExcelWriter(path) as writer:
        pd.DataFrame(README + [("Run", f"{len(tasks)} perils, {simulated:,} simulated years, {years[1]:,} catfile "
                                       f"years, {len(effects)} analyses in {seconds:.0f} s")],
                     columns=["item", "value"]).to_excel(writer, sheet_name="Read me", index=False)
        table.to_excel(writer, sheet_name="Checks", index=False)
        effects.drop(columns=["lobs"], errors="ignore").to_excel(writer, sheet_name="Effects", index=False)
        timings.to_excel(writer, sheet_name="Timings", index=False)
    counts = table["status"].value_counts()
    print(f"{len(tasks)} perils, {len(effects)} analyses in {seconds:.0f} s; OK {counts.get('OK', 0)}, "
          f"WARNING {counts.get('WARNING', 0)}, PROBLEM {counts.get('PROBLEM', 0)}: {path}")
    for _, r in table[table["status"] != "OK"].iterrows():
        print(f"  {r['status']} | {r['peril']} | {r['kind']} | {r['problems']}")
    return 1 if counts.get("PROBLEM", 0) else 0


if __name__ == "__main__":
    sys.exit(main())
