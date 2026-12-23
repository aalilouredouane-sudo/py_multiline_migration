"""Generate a previous year (N-1) input folder with known changes from an N input folder.

    python tools/generate_previous_year_inputs.py <N input folder> <new folder> [--r-compatible] [--run]

Writes, in <new folder> (which must not exist; the N folder is only read):

    previous/            N-1 input folder (current format, target year N - 1)
    current/             copy of the N folder, with the LoB mapping files of the renamed LoBs and the
                         Run sheet pointing to ../previous (cell 'Previous year input folder')
    known_changes.csv    the changes made, one row per change: peril, kind, expected step, LoB, item,
                         N-1 value, N value

Changes (known, so that the year-on-year analysis can be checked against them):
  * the peril with the most LoBs gets every kind of change that applies to it, the one with the
    fewest none (N-1 = N), the others two kinds each, in turn, so that every kind appears several
    times;
  * kinds and expected step: frequency (2), miss factor (3), PML (4), threshold (5), scenario loss
    at RP1 (6), custom table (6), severity law (7), correlation of one pair (8), LoB of N-1 only
    (1, deleted), LoB of N only (9, new), renamed LoB (9: mapping file, N name taken at step 9)
    and amounts of N-1 in Thousands (no step: converted);
  * a change that would make the N-1 inputs invalid is not made (another LoB or kind is taken);
    the N-1 folder is read and calibrated at the end: the tool stops if it is not valid.

--r-compatible: no renamed LoB and no unit change (the R AoC matches the LoBs by name, amounts in
the same unit), for the parity with an R AoC run (tools/compare_yoy_with_r.py).
--run: then runs the previous year (outputs/previous), the current year with its year-on-year
analysis (outputs/current, published figures of outputs/previous) and checks the changes found
by the analysis against known_changes.csv (check_changes.csv; exit code 1 on a difference).
"""

import argparse
import csv
import shutil
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from multiline.calibration import calibrate_peril  # noqa: E402
from multiline.frequency import peril_frequency  # noqa: E402
from multiline.inputs import load_perils, read_parameters, read_run_settings  # noqa: E402
from multiline.issues import IssueLog  # noqa: E402
from multiline.model import SeverityLaw  # noqa: E402
from multiline.pipeline import find_peril_dirs  # noqa: E402
from multiline.workbooks import FOLDER_KEY, PARAMETERS_FILE, build_parameters_workbook, read_parameters_workbook  # noqa: E402,E501
from multiline.yoy import lob_problems  # noqa: E402
from multiline.yoy_inputs import MAPPING_FILE  # noqa: E402

PREVIOUS, CURRENT, MANIFEST, CHECK = "previous", "current", "known_changes.csv", "check_changes.csv"
MANIFEST_HEADER = ["peril", "kind", "step", "LoB", "item", "N-1 value", "N value"]

# kind -> (expected step, item of yoy_changes.csv); None: no step (the analysis sees no change)
KINDS = {
    "frequency": ("2", "frequency"),
    "miss factor": ("3", "miss factor"),
    "PML": ("4", "PML"),
    "threshold": ("5", "threshold"),
    "scenario loss": ("6", "scenarios"),
    "custom table": ("6", "scenarios"),
    "severity law": ("7", "severity law"),
    "correlation": ("8", "correlations"),
    "deleted LoB": ("1", "LoB removed"),
    "new LoB": ("9", "LoB added"),
    "renamed LoB": ("9", "LoB renamed"),
    "amount unit": (None, None),
}
R_INCOMPATIBLE = ("renamed LoB", "amount unit")
FITTED_LAWS = (SeverityLaw.LOGNORMAL, SeverityLaw.WEIBULL, SeverityLaw.GPD)
LAW_NAMES = {SeverityLaw.LOGNORMAL: "Lognormale", SeverityLaw.WEIBULL: "Weibull", SeverityLaw.GPD: "Generalized Pareto",
             SeverityLaw.PARETO_RT: "Pareto Right Truncated"}
FREQUENCY_FACTOR = 1.15        # N = N-1 x 1.15
PSD_TOLERANCE = -1e-10


# ------------------------------------------------------------------------------------ N-1 peril in memory

class PreviousPeril:
    """Inputs of an N-1 peril being built from the N peril: row of the Perils sheet, LoBs, correlation."""

    def __init__(self, peril, row):
        self.peril = peril
        self.row = dict(row)
        self.row["target_year"] = int(row["target_year"]) - 1
        self.lobs = dict(peril.lobs)                       # N-1 name -> LobInputs
        self.order = list(peril.input_order or peril.lobs)
        self.correlation = peril.correlation.copy()
        self.renamed = {}                                  # N-1 name -> N name
        self.changes = []                                  # manifest rows
        self.unit_factor = 1.0

    def frequency(self):
        return peril_frequency(float(self.row["frequency_mean"]), float(self.row["frequency_variance"]))

    def touched(self):
        """LoBs (N-1 names) already changed, renamed or added: not taken for another change."""
        lobs = set(self.renamed)
        for row in self.changes:
            lobs.update(row[3].split(" / "))
        return lobs

    def record(self, kind, lob, previous, current):
        step, item = KINDS[kind]
        self.changes.append([self.peril.name, kind, step or "", lob, item or "", previous, current])

    def valid_lob(self, lob):
        return not lob_problems(lob, self.frequency())

    def psd(self, matrix):
        return float(np.linalg.eigvalsh(matrix.to_numpy(dtype=float)).min()) >= PSD_TOLERANCE


def fitted(previous, exclude=()):
    touched = previous.touched()
    return [name for name, lob in previous.lobs.items() if not lob.is_custom and name not in exclude
            and name not in touched and lob.severity_law in FITTED_LAWS]


def scenario_change(previous, kind, field, factor):
    """Multiply one scenario field of the first fitted LoB that stays valid."""
    for name in fitted(previous):
        lob = previous.lobs[name]
        value = getattr(lob.scenario, field)
        candidate = replace(lob, scenario=replace(lob.scenario, **{field: value * factor}))
        if previous.valid_lob(candidate):
            previous.lobs[name] = candidate
            previous.record(kind, name, value * factor, value)
            return True
    return False


def apply_kind(previous, kind):
    """Make one change of the given kind in the N-1 peril; False when it does not apply."""
    names = [n for n in previous.lobs if n not in previous.touched()]
    if kind == "frequency":
        mean, variance = float(previous.row["frequency_mean"]), float(previous.row["frequency_variance"])
        new_mean = mean / FREQUENCY_FACTOR
        new_variance = variance / FREQUENCY_FACTOR if variance > mean else new_mean
        frequency = peril_frequency(new_mean, new_variance)
        if any(lob_problems(lob, frequency) for lob in previous.lobs.values()):
            return False
        previous.row.update(frequency_mean=new_mean, frequency_variance=new_variance)
        previous.record(kind, "", f"{new_mean!r} / {new_variance!r}", f"{mean!r} / {variance!r}")
        return True
    if kind == "miss factor":
        for name in names:
            lob = previous.lobs[name]
            value = round(lob.miss_factor + 0.1 if lob.miss_factor <= 0.6 else lob.miss_factor - 0.1, 2)
            candidate = replace(lob, miss_factor=value)
            if previous.valid_lob(candidate):
                previous.lobs[name] = candidate
                previous.record(kind, name, value, lob.miss_factor)
                return True
        return False
    if kind == "PML":
        return scenario_change(previous, kind, "pml", 1.25)
    if kind == "threshold":
        return scenario_change(previous, kind, "threshold", 0.8)
    if kind == "scenario loss":
        return scenario_change(previous, kind, "loss_1", 0.9)
    if kind == "custom table":
        for name in names:
            lob = previous.lobs[name]
            if lob.is_custom:
                previous.lobs[name] = replace(lob, custom_losses=np.asarray(lob.custom_losses, dtype=float) * 0.9)
                previous.record(kind, name, "table x 0.9", "table")
                return True
        return False
    if kind == "severity law":
        for name in fitted(previous):
            lob = previous.lobs[name]
            for law in FITTED_LAWS:
                if law != lob.severity_law:
                    candidate = replace(lob, severity_law=law)
                    if previous.valid_lob(candidate) and calibrates(previous, name, candidate):
                        previous.lobs[name] = candidate
                        previous.record(kind, name, law.value, lob.severity_law.value)
                        return True
        return False
    if kind == "correlation":
        if len(names) < 2:
            return False
        a, b = sorted(names)[:2]
        value = float(previous.correlation.loc[a, b])
        for new in (round(value - 0.1, 2), round(value + 0.1, 2)):
            if -1 < new < 1:
                matrix = previous.correlation.copy()
                matrix.loc[a, b] = matrix.loc[b, a] = new
                if previous.psd(matrix):
                    previous.correlation = matrix
                    previous.record(kind, f"{a} / {b}", new, value)
                    return True
        return False
    if kind == "deleted LoB":
        if not names:
            return False
        source = names[0]
        extra = f"{source}_Previous"
        if extra in previous.lobs:
            return False
        matrix = previous.correlation.copy()
        matrix[extra] = matrix[source]
        matrix.loc[extra] = matrix[source]
        for rho in (0.8, 0.5, 0.2, 0.0):
            matrix.loc[extra, source] = matrix.loc[source, extra] = rho
            matrix.loc[extra, extra] = 1.0
            if previous.psd(matrix):
                previous.correlation = matrix
                previous.lobs[extra] = replace(previous.lobs[source], name=extra)
                previous.order.append(extra)
                previous.record(kind, extra, extra, "")
                return True
        return False
    if kind == "new LoB":
        if not names or len(previous.lobs) < 2:
            return False
        name = sorted(names)[-1]
        del previous.lobs[name]
        previous.order.remove(name)
        previous.correlation = previous.correlation.drop(index=name, columns=name)
        previous.record(kind, name, "", name)
        return True
    if kind == "renamed LoB":
        if not names:
            return False
        name = sorted(names)[0]
        old = f"{name}_Old"
        previous.lobs[old] = replace(previous.lobs.pop(name), name=old)
        previous.order[previous.order.index(name)] = old
        previous.correlation = previous.correlation.rename(index={name: old}, columns={name: old})
        previous.renamed[old] = name
        previous.record(kind, name, old, name)
        return True
    if kind == "amount unit":
        if previous.row.get("amount_unit") != "Units" or not all(exact_thousands(lob) for lob in previous.lobs.values()):
            return False
        previous.unit_factor = 1e-3
        previous.row["amount_unit"] = "Thousands"
        previous.record(kind, "", "Thousands", "Units")
        return True
    raise ValueError(kind)


def amounts(lob):
    if lob.is_custom:
        return list(np.asarray(lob.custom_losses, dtype=float))
    s = lob.scenario
    return [s.threshold, s.loss_1, s.loss_2, s.pml]


def exact_thousands(lob):
    """The amounts of the LoB come back exactly after a conversion to Thousands and back."""
    return all((value * 1e-3) * 1e3 == value for value in amounts(lob))


def calibrates(previous, name, lob):
    """The LoB calibrates with this law (the law is the chosen one)."""
    peril = replace(previous.peril, lobs={name: lob},
                    correlation=pd.DataFrame([[1.0]], index=[name], columns=[name]),
                    parameters=replace(previous.peril.parameters,
                                       frequency_mean=float(previous.row["frequency_mean"]),
                                       frequency_variance=float(previous.row["frequency_variance"])),
                    input_order=[name])
    return calibrate_peril(peril, IssueLog()).complete


# ------------------------------------------------------------------------------------ writing

def number(value):
    return repr(float(value))


def write_table(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def write_previous_peril(folder, previous):
    """Write the CSV files of an N-1 peril (English style, full precision)."""
    write_peril_files(folder, previous.lobs, previous.order, previous.correlation, previous.unit_factor,
                      previous.peril.name)


def write_peril_files(folder, lobs, order, correlation, factor=1.0, name=""):
    """Write the input CSV files of a peril (English style, full precision): lobs {name: LobInputs},
    order: LoB order of the correlation matrix file (catfile columns), amounts written x factor.
    Also used by tools/check_yoy_standalone.py for the inputs of a year-on-year step."""
    folder.mkdir(parents=True)
    f = factor
    write_table(folder / "Multiline_miss_factors.csv", ["LoBName", "MissFactor"],
                [[n, number(lobs[n].miss_factor)] for n in order])
    write_table(folder / "Multiline_severity_correlation_matrix.csv", [""] + order,
                [[a] + [number(correlation.loc[a, b]) for b in order] for a in order])
    scenario = [n for n in order if not lobs[n].is_custom]
    custom = [n for n in order if lobs[n].is_custom]
    if scenario:
        rows = []
        for n in scenario:
            s = lobs[n].scenario
            rows.append([n, number(s.threshold * f), number(s.return_period_1), number(s.loss_1 * f),
                         number(s.return_period_2), number(s.loss_2 * f), number(s.pml * f)])
        write_table(folder / "Multiline_loss_scenarios.csv",
                    ["LoBName", "Threshold", "RP1", "Loss_RP1", "RP2", "Loss_RP2", "Limit"], rows)
        write_table(folder / "Distributions_LoB.csv", ["LoBName", "Distribution"],
                    [[n, LAW_NAMES[lobs[n].severity_law]] for n in scenario])
    if custom:
        percentiles = lobs[custom[0]].custom_percentiles
        for n in custom[1:]:
            if not np.array_equal(lobs[n].custom_percentiles, percentiles):
                raise SystemExit(f"{name}: custom tables with different percentiles are not handled")
        write_table(folder / "Multiline_loss_custom.csv", ["Percentile"] + custom,
                    [[number(p)] + [number(lobs[n].custom_losses[i] * f) for n in custom]
                     for i, p in enumerate(percentiles)])


def plan(role, turn, kinds):
    """Kinds tried for a peril: every kind ("all"), none ("none"), else two, starting at its turn."""
    if role == "all":
        return list(kinds), len(kinds)
    if role == "none":
        return [], 0
    start = (2 * turn) % len(kinds)
    return kinds[start:] + kinds[:start], 2


def generate(source, target, r_compatible=False):
    """Write target/previous, target/current and target/known_changes.csv. Returns the manifest rows."""
    source, target = Path(source).resolve(), Path(target).resolve()
    if target.exists():
        raise SystemExit(f"{target} already exists: choose a new folder (nothing is overwritten).")
    if target == source or source in target.parents or target in source.parents:
        raise SystemExit("the new folder must be outside the N input folder (and not contain it)")
    log = IssueLog()
    workbook = read_parameters(source, log)
    settings = read_run_settings(source, log, workbook)
    perils = load_perils(source, find_peril_dirs(source), settings, workbook, log)
    bad = [name for name, (peril, peril_log) in perils.items() if peril is None or peril_log.has_errors]
    if log.has_errors or bad:
        raise SystemExit(f"the N folder has errors ({', '.join(bad) or 'parameters.xlsx'}): fix them first")
    run_values, rows = read_parameters_workbook(source / PARAMETERS_FILE)
    rows = {row[FOLDER_KEY]: row for _, row in rows}
    kinds = [k for k in KINDS if not (r_compatible and k in R_INCOMPATIBLE)]

    target.mkdir(parents=True)
    shutil.copytree(source, target / CURRENT)
    previous_rows, manifest = [], []
    sizes = {name: len(peril.lobs) for name, (peril, _) in perils.items()}
    every = max(sizes, key=lambda name: (sizes[name], name))       # most LoBs: every kind of change
    unchanged = min(sizes, key=lambda name: (sizes[name], name))   # fewest LoBs: N-1 = N
    turn = 0
    for name, (peril, _) in perils.items():
        previous = PreviousPeril(peril, rows[name])
        role = "all" if name == every else "none" if name == unchanged and len(perils) > 1 else "other"
        tried, wanted = plan(role, turn, kinds)
        turn += role == "other"
        made = 0
        for kind in tried:
            if made >= wanted:
                break
            made += apply_kind(previous, kind)
        write_previous_peril(target / PREVIOUS / name, previous)
        previous_rows.append({key: value for key, value in previous.row.items() if value is not None})
        if previous.renamed:
            write_table(target / CURRENT / name / MAPPING_FILE, ["LoB_previous_year", "LoB"],
                        [[old, new] for old, new in previous.renamed.items()])
        manifest += previous.changes
    previous_run = {key: value for key, value in run_values.items() if value is not None}
    previous_run.update(previous_year_inputs=None, previous_year_outputs=None,
                        run_name=f"{run_values.get('run_name') or 'run'}_previous")
    build_parameters_workbook(target / PREVIOUS / PARAMETERS_FILE,
                              {k: v for k, v in previous_run.items() if v is not None}, previous_rows)
    current_run = {key: value for key, value in run_values.items() if value is not None}
    current_run["previous_year_inputs"] = f"../{PREVIOUS}"
    current_rows = [{k: v for k, v in row.items() if v is not None}
                    for _, row in read_parameters_workbook(target / CURRENT / PARAMETERS_FILE)[1]]
    build_parameters_workbook(target / CURRENT / PARAMETERS_FILE, current_run, current_rows)
    write_table(target / MANIFEST, MANIFEST_HEADER, manifest)
    check_previous(target / PREVIOUS)
    return manifest


def check_previous(folder):
    """The N-1 folder is read without error and every peril calibrates."""
    log = IssueLog()
    workbook = read_parameters(folder, log)
    settings = read_run_settings(folder, log, workbook)
    perils = load_perils(folder, find_peril_dirs(folder), settings, workbook, log)
    problems = [f"{name}: {issue.describe()}" for name, (peril, peril_log) in perils.items()
                for issue in peril_log.errors]
    problems += [f"{name}: not calibrated" for name, (peril, peril_log) in perils.items()
                 if peril is not None and not calibrate_peril(peril, IssueLog()).complete]
    if log.has_errors or problems:
        raise SystemExit("internal error, the generated N-1 folder is not valid:\n  " + "\n  ".join(
            [i.describe() for i in log.errors] + problems))


# ------------------------------------------------------------------------------------ check of a run

def check_changes(manifest_path, output_dir):
    """Compare the changes found by the year-on-year analysis (yoy_changes.csv of every peril) with the
    known changes. Returns rows [peril, step, LoB, item, status, detail]; status OK or DIFFERENCE.

    A known change must be found at its step, or later with the note "deferred from an earlier step";
    the analysis must find no other change (published figures and deferral notes aside); a peril whose
    changes have no step (amount unit) or none must have no change; the method effect (0b - 0a) must
    be 0 (rounding aside).
    """
    manifest = pd.read_csv(manifest_path, dtype=str, keep_default_na=False)
    expected = {}
    for row in manifest.itertuples():
        expected.setdefault(row.peril, set())
        if row.step:
            expected[row.peril].add((row.step, row.LoB, row.item))
    results = []
    perils = sorted(set(manifest["peril"]) | {path.parent.parent.relative_to(output_dir).as_posix()
                                              for path in Path(output_dir).glob("**/yoy/yoy_changes.csv")})
    for peril in perils:
        path = Path(output_dir) / peril / "yoy" / "yoy_changes.csv"
        if not path.is_file():
            results.append([peril, "", "", "", "DIFFERENCE", "no yoy_changes.csv (analysis not done)"])
            continue
        found = pd.read_csv(path, dtype=str, keep_default_na=False)
        found = found[(found["item"] != "published figures") & ~found["note"].str.startswith("deferred to")]
        seen = {(r.step, r.LoB, r.item): r.note for r in found.itertuples()}
        wanted = expected.get(peril, set())
        for step, lob, item in sorted(wanted):
            match = [(s, note) for (s, l, i), note in seen.items() if l == lob and i == item]
            if any(s == step for s, _ in match):
                results.append([peril, step, lob, item, "OK", "found at its step"])
            elif any(s > step and note.startswith("deferred from") for s, note in match):
                s = min(s for s, _ in match)
                results.append([peril, step, lob, item, "OK", f"found at step {s}, deferred (invalid mix)"])
            else:
                results.append([peril, step, lob, item, "DIFFERENCE", "known change not found"])
        for (step, lob, item), note in sorted(seen.items()):
            if not any(lob == l and item == i for _, l, i in wanted):
                results.append([peril, step, lob, item, "DIFFERENCE", "change found but not made"])
        if not wanted and not seen:
            results.append([peril, "", "", "", "OK", "no change made, none found"])
        results.append(method_effect(peril, Path(output_dir) / peril / "yoy" / "yoy.csv"))
    return results


METHOD_TOLERANCE = 1e-9     # relative; the published catfile keeps 15 significant digits


def method_effect(peril, path):
    """Row of check_changes.csv: N-1 recomputed (0b) = N-1 published (0a), the same inputs run again
    with the same random numbers (renamed LoBs keep their N-1 names until step 9)."""
    item = "method effect (0b - 0a)"
    if not path.is_file():
        return [peril, "", "", item, "DIFFERENCE", "no yoy.csv"]
    table = pd.read_csv(path, dtype={"step": str})
    table = table[table["column"] == "Total_Loss"].set_index("step")
    if "0a" not in table.index:
        return [peril, "", "", item, "DIFFERENCE", "no published figures (step 0a)"]
    gaps = {name: abs(table.loc["0b", name] - table.loc["0a", name]) / max(abs(table.loc["0a", name]), 1.0)
            for name in ("mean annual loss", "AEP 200", "OEP 200", "STEC")}
    largest = max(gaps.values())
    return [peril, "", "", item, "OK" if largest <= METHOD_TOLERANCE else "DIFFERENCE",
            f"largest relative gap {largest:.1e}"]


def run_and_check(target, workers=None):
    """Run the previous year, then the current year with its year-on-year analysis; check the changes."""
    from multiline.pipeline import run
    from multiline.workbooks import read_parameters_workbook as read_workbook
    target = Path(target)
    outputs = target / "outputs"
    code = run(target / PREVIOUS, output_dir=outputs / PREVIOUS, workers=workers)
    if code != 0:
        print(f"previous year run: exit code {code}")
    run_values, rows = read_workbook(target / CURRENT / PARAMETERS_FILE)
    run_values = {k: v for k, v in run_values.items() if v is not None}
    run_values["previous_year_outputs"] = str(outputs / PREVIOUS)
    build_parameters_workbook(target / CURRENT / PARAMETERS_FILE, run_values,
                              [{k: v for k, v in row.items() if v is not None} for _, row in rows])
    code = run(target / CURRENT, output_dir=outputs / CURRENT, workers=workers)
    if code != 0:
        print(f"current year run: exit code {code}")
    results = check_changes(target / MANIFEST, outputs / CURRENT)
    write_table(target / CHECK, ["peril", "step", "LoB", "item", "status", "detail"], results)
    differences = [row for row in results if row[4] != "OK"]
    print(f"{len(results) - len(differences)} OK, {len(differences)} difference(s): {target / CHECK}")
    for row in differences:
        print("  " + " | ".join(row))
    return 1 if differences else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path, help="N input folder (read only)")
    parser.add_argument("target", type=Path, help="new folder (must not exist)")
    parser.add_argument("--r-compatible", action="store_true", help="no renamed LoB, no unit change")
    parser.add_argument("--run", action="store_true", help="run both years and check the changes found")
    args = parser.parse_args(argv)
    manifest = generate(args.source, args.target, args.r_compatible)
    kinds = sorted({row[1] for row in manifest})
    print(f"{args.target.resolve()}: {len(manifest)} known change(s) of {len(kinds)} kind(s) ({', '.join(kinds)})")
    return run_and_check(args.target.resolve()) if args.run else 0


if __name__ == "__main__":
    sys.exit(main())
