"""Compare the year-on-year analysis of the Python tool with the analysis of change (AoC) of the R tool.

    python tools/compare_yoy_with_r.py <generated folder> <work folder> [--perils P ...] [--years N] [--jobs N]
    python tools/compare_yoy_with_r.py <generated folder> <work folder> --compare-only

<generated folder>: made by tools/generate_previous_year_inputs.py --r-compatible (previous/ and
current/ input folders, known_changes.csv). <work folder>: new folder, or the folder of an earlier
call (the R runs already done are kept: an R AoC run takes about a minute per LoB).

For each peril:
  1. R on the N-1 inputs (legacy input folder written from previous/, AoC off): its Result Report;
  2. the Result Report as the R AoC reads it: in production the user opens it in Excel, which computes
     the formulas of its sheet Input_parameters (VLOOKUP of each parameter in the sheet Raw data);
     here the values of Raw data are written in that sheet (tools/r_recalculate_report.R, on a copy);
  3. R on the N inputs with AoC_bool = Yes, aoc_inputs = N-1 CSV files + N-1 R outputs: steps Step0
     (N-1) to Step7 and Central (N);
  4. Python: run_yoy on the same N-1 and N inputs, same simulated and catfile years;
  5. comparison of the states that are the same in both tools (same groups of inputs switched): the
     total mean, AEP 200 and STEC of the catfile, z = (Python - R) / standard error of the difference
     (each tool has its own random numbers: Monte Carlo noise of 2 runs), |z| <= 4.5; the change
     N - N-1 likewise. The R and Python steps are cut differently (R: severity points in one step,
     miss factors after the correlations): an intermediate state is compared only when it is the
     same in both tools for this peril.

Output: <work folder>/yoy_parity.xlsx (Read me, Comparisons, Steps, R steps). The generated folder is
only read.
"""

import argparse
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd

TOOLS = Path(__file__).resolve().parent
REPO = TOOLS.parent
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(REPO))
from compare_sample_with_r import Z_BOUND, run_r, write_r_inputs  # noqa: E402
from multiline.inputs import load_perils, read_parameters, read_run_settings  # noqa: E402
from multiline.issues import IssueLog  # noqa: E402
from multiline.pipeline import find_peril_dirs  # noqa: E402
from multiline.simulation import TOTAL  # noqa: E402
from multiline.workbooks import FOLDER_KEY, PARAMETERS_FILE, read_parameters_workbook  # noqa: E402
from multiline.yoy import run_yoy  # noqa: E402
from multiline.yoy_inputs import load_previous_year  # noqa: E402

RECALCULATE = TOOLS / "r_recalculate_report.R"
FROZEN = REPO / "tests" / "data" / "r_reference" / "yoy"      # extract frozen for the test PAR-007
FROZEN_YEARS = 200_000                                       # simulated years of the frozen extract
DUMP = TOOLS / "r_dump_aoc_steps.R"
# Groups of inputs switched (cumulated) after each step, as each tool cuts them
FREQUENCY, MISS, PML, THRESHOLD, SCENARIOS, LAW, CORRELATION, DELETED, NEW = (
    "frequency", "miss factor", "PML", "threshold", "scenarios", "severity law", "correlation", "deleted LoB", "new LoB")
PYTHON_CUMULATED = {"0b": [], "0c": [], "1": [DELETED], "2": [FREQUENCY], "3": [MISS], "4": [PML], "5": [THRESHOLD],
                    "6": [SCENARIOS], "7": [LAW], "8": [CORRELATION], "9": [NEW]}
# R: its Step0 already leaves out the LoBs absent from N (common LoBs only, 1-datatreatment.R names_dup):
# the N-1 state is the R N-1 run itself.
R_CUMULATED = {"N-1 run": [], "Step0": [DELETED], "Step1": [FREQUENCY], "Step2": [PML, THRESHOLD, SCENARIOS], "Step3": [LAW],
               "Step4": [CORRELATION], "Step5": [MISS], "Step6": [NEW], "Step7": [], "Central": []}
KIND_GROUP = {"frequency": FREQUENCY, "miss factor": MISS, "PML": PML, "threshold": THRESHOLD,
              "scenario loss": SCENARIOS, "custom table": SCENARIOS, "severity law": LAW,
              "correlation": CORRELATION, "deleted LoB": DELETED, "new LoB": NEW}
INDICATORS = {"mean": ("mean", "se_mean"), "AEP 200": ("aep_200", "se_aep_200"), "STEC": ("stec", "se_stec")}


def cumulated(table, changed):
    """{step: frozenset of the changed groups switched so far}."""
    done, states = set(), {}
    for step, groups in table.items():
        done |= set(groups) & changed
        states[step] = frozenset(done)
    return states


# ------------------------------------------------------------------------------------ R runs

def peril_row(folder, peril):
    return {row[FOLDER_KEY]: row for _, row in read_parameters_workbook(folder / PARAMETERS_FILE)[1]}[peril]


def r_peril(generated, work, peril, years):
    """R N-1 run and R AoC run of one peril (skipped when already done). Returns (status, seconds)."""
    leaf = peril.split("/")[-1]
    folder = work / "r" / peril.replace("/", "__")
    done = folder / "done.txt"
    if done.is_file():
        return done.read_text(encoding="utf-8").strip(), 0.0
    if folder.exists():
        return f"incomplete earlier run in {folder}: remove it by hand to run it again", 0.0
    run_values = {"simulated_years": years[0], "catfile_years": years[1]}
    started = time.time()
    prev = folder / "previous"
    write_r_inputs(generated / "previous" / peril, peril_row(generated / "previous", peril), run_values,
                   prev / "inputs" / leaf)
    ok, _, prev_out = run_r(prev / "inputs" / leaf, prev)
    if not ok:
        return "R N-1 run failed (see previous/run.log)", time.time() - started
    cur = folder / "current"
    target = cur / "inputs" / leaf
    write_r_inputs(generated / "current" / peril, peril_row(generated / "current", peril), run_values, target)
    choice = target / "user_choice" / "user_choice_parameters.xlsx"
    workbook = openpyxl.load_workbook(choice)
    for line in workbook.worksheets[0].iter_rows(min_row=2, max_col=2):
        if line[0].value == "AoC_bool":
            line[1].value = "Yes"
    workbook.save(choice)
    aoc = target / "aoc_inputs"
    shutil.copytree(generated / "previous" / peril, aoc / "Inputs")
    shutil.copytree(prev_out, aoc / "Outputs")
    report = next((aoc / "Outputs" / "3.Reporting").glob("*Result_Report.xlsx"))
    subprocess.run(["Rscript", str(RECALCULATE), str(report)], check=True, capture_output=True)
    ok, _, _ = run_r(target, cur)
    status = "OK" if ok else "R AoC run failed (see current/run.log)"
    if ok:
        done.write_text(status, encoding="utf-8")
    return status, time.time() - started


def r_figures(work, peril, years):
    """DataFrame of the R steps of a peril: step, inputs read back, figures and standard errors."""
    base = work / "r" / peril.replace("/", "__")
    leaf = peril.split("/")[-1]
    out = base / "r_steps.csv"
    if not out.is_file():
        subprocess.run(["Rscript", str(DUMP), str(base / "current" / "outputs" / leaf), str(out), str(years[0]),
                        str(base / "previous" / "outputs" / leaf)], check=True, capture_output=True)
    return pd.read_csv(out)


# ------------------------------------------------------------------------------------ Python

def python_steps(generated, perils, years):
    """{peril: YoyResult} of the Python analysis, at the given years."""
    current = generated / "current"
    log = IssueLog()
    workbook = read_parameters(current, log)
    settings = read_run_settings(current, log, workbook)
    loaded = load_perils(current, find_peril_dirs(current), settings, workbook, log)
    previous_year = load_previous_year(settings, loaded, current)
    return {peril: run_yoy(previous_year.perils[peril], loaded[peril][0], years, years, None, IssueLog())
            for peril in perils}


def freeze(generated, perils, r_tables, manifest, years):
    """Freeze the inputs and the R figures of the compared perils in tests/data/r_reference/yoy (PAR-007):
    inputs/previous and inputs/current (CSV files and parameters.xlsx of these perils only),
    known_changes.csv and r_steps.csv. Refuses to overwrite an existing extract."""
    from multiline.workbooks import build_parameters_workbook
    if FROZEN.exists():
        raise SystemExit(f"{FROZEN} exists: remove it by hand to freeze a new extract")
    for year, extra in (("previous", {}), ("current", {"previous_year_inputs": "../previous"})):
        run_values, rows = read_parameters_workbook(generated / year / PARAMETERS_FILE)
        rows = {row[FOLDER_KEY]: row for _, row in rows}
        for peril in perils:
            shutil.copytree(generated / year / peril, FROZEN / "inputs" / year / peril)
        run = {k: v for k, v in run_values.items() if v is not None and not k.startswith("previous_year")}
        run.update(simulated_years=years[0], catfile_years=years[1], plots="No", **extra)
        build_parameters_workbook(FROZEN / "inputs" / year / PARAMETERS_FILE, run,
                                  [{k: v for k, v in rows[p].items() if v is not None} for p in perils])
    manifest[manifest["peril"].isin(perils)].to_csv(FROZEN / "known_changes.csv", index=False)
    pd.concat(r_tables).to_csv(FROZEN / "r_steps.csv", index=False, float_format="%.17g")
    print(f"frozen: {FROZEN}")


# ------------------------------------------------------------------------------------ comparison

def compare(peril, changed, yoy, r_steps):
    rows = []
    python_states = cumulated(PYTHON_CUMULATED, changed)
    r_states = cumulated(R_CUMULATED, changed)
    r_by_step = r_steps.set_index("step")
    figures = {step.step.id: step.figures[TOTAL] for step in yoy.steps}

    def add(label, r_step, py_step, r_values, py_values, se):
        for name, (key, se_key) in INDICATORS.items():
            gap = py_values[key] - r_values[key]
            z = gap / se[se_key] if se[se_key] > 0 else (0.0 if gap == 0 else np.inf)
            rows.append({"peril": peril, "comparison": label, "R step": r_step, "Python step": py_step,
                         "figure": name, "R": r_values[key], "Python": py_values[key], "Python - R": gap,
                         "relative gap": gap / r_values[key] if r_values[key] else None,
                         "standard error of the gap": se[se_key], "z": z,
                         "status": "OK" if abs(z) <= Z_BOUND else "UNEXPLAINED"})

    # same states: the first R step and the first Python step with the same groups switched (R steps
    # with the same inputs have the same figures: same seed)
    seen = set()
    for r_step, state in r_states.items():
        if r_step in ("Step7", "Central") or state in seen:
            continue
        seen.add(state)
        py_step = [step for step, s in python_states.items() if s == state and step in figures]
        if not py_step:
            continue
        r_values = r_by_step.loc[r_step]
        se = {k: float(np.hypot(r_values[k], r_values[k])) for _, k in INDICATORS.values()}
        groups = ", ".join(sorted(state)) or "none (N-1)"
        add(f"same inputs: {groups}", r_step, py_step[0], r_values, figures[py_step[0]], se)
    r_values = r_by_step.loc["Central"]
    se = {k: float(np.hypot(r_values[k], r_values[k])) for _, k in INDICATORS.values()}
    add("N", "Central", "9", r_values, figures["9"], se)
    # change N - N-1: R Central - R N-1 run against Python 9 - 0b (4 runs, independent noise assumed)
    r_change = {k: r_by_step.loc["Central", k] - r_by_step.loc["N-1 run", k] for k, _ in INDICATORS.values()}
    py_change = {k: figures["9"][k] - figures["0b"][k] for k, _ in INDICATORS.values()}
    se = {s: float(np.sqrt(2 * r_by_step.loc["Central", s] ** 2 + 2 * r_by_step.loc["N-1 run", s] ** 2))
          for _, s in INDICATORS.values()}
    add("change N - N-1", "Central - N-1 run", "9 - 0b", r_change, py_change, se)
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("generated", type=Path)
    parser.add_argument("work", type=Path)
    parser.add_argument("--perils", nargs="*", help="perils (folders) to compare; default: all")
    parser.add_argument("--years", type=int, default=FROZEN_YEARS, help="simulated years (catfile: 50,000, as R)")
    parser.add_argument("--jobs", type=int, default=6, help="R runs at once")
    parser.add_argument("--compare-only", action="store_true", help="no new R run")
    parser.add_argument("--freeze", action="store_true", help="freeze the extract of the test PAR-007")
    args = parser.parse_args(argv)
    generated, work = args.generated.resolve(), args.work.resolve()
    if generated in work.parents or work == generated:
        raise SystemExit("the work folder must be outside the generated folder")
    years = (args.years, 50_000)
    manifest = pd.read_csv(generated / "known_changes.csv", dtype=str, keep_default_na=False)
    perils = args.perils or sorted(set(manifest["peril"]))
    work.mkdir(parents=True, exist_ok=True)

    if not args.compare_only:
        with ThreadPoolExecutor(args.jobs) as pool:
            for peril, (status, seconds) in zip(perils, pool.map(lambda p: r_peril(generated, work, p, years), perils)):
                print(f"{peril}: R {status} ({seconds / 60:.1f} min)")
    ready = [p for p in perils if (work / "r" / p.replace("/", "__") / "done.txt").is_file()]
    print(f"Python year-on-year of {len(ready)} peril(s) at {years[0]:,} years")
    results = python_steps(generated, ready, years)
    rows, steps, r_tables = [], [], []
    for peril in ready:
        changed = {KIND_GROUP[k] for k in manifest.loc[manifest["peril"] == peril, "kind"] if k in KIND_GROUP}
        r_steps = r_figures(work, peril, years)
        r_tables.append(r_steps.assign(peril=peril))
        rows += compare(peril, changed, results[peril], r_steps)
        for step in results[peril].steps:
            steps.append({"peril": peril, "step": step.step.id, "name": step.step.name, "computed": step.computed,
                          **{f"Python {k}": v for k, v in step.figures[TOTAL].items()}})
    table = pd.DataFrame(rows)
    path = work / "yoy_parity.xlsx"
    notes = pd.DataFrame({"note": [
        f"Generated folder: {generated}", f"Date: {datetime.now():%Y-%m-%d %H:%M}",
        f"Simulated years {years[0]:,}, catfile years {years[1]:,} (both tools).",
        "R: N-1 run = the R run of the N-1 inputs (its Result Report is read by the AoC); Step0 = N-1 rebuilt by the "
        "AoC with the LoBs common to N only (deleted LoBs already left out), Step1 = frequency, Step2 = "
        "severity points (PML, threshold, scenarios, custom tables), Step3 = laws, Step4 = correlations, Step5 = miss "
        "factors, Step6 = new LoBs, Step7 = seed of N (= Central, the N run).",
        "Python: 0b N-1, 1 deleted LoBs, 2 frequency, 3 miss factors, 4 PML, 5 threshold, 6 scenarios, 7 laws, "
        "8 correlations, 9 new LoBs (= N).",
        "A state is compared when both tools have switched the same groups of inputs (among those changed in the "
        "peril); figures of the catfile, total.",
        "Standard error of a gap: sqrt(2) x the standard error of the R figure (same years in both tools), from the R "
        "catfile of the step: mean sd / sqrt(simulated years); AEP 200 sqrt(p(1-p)/n) / density at the quantile.",
        f"|z| <= {Z_BOUND}: OK (Monte Carlo noise); else UNEXPLAINED.",
        "The R AoC reads the N-1 Result Report after Excel has computed its formulas; tools/r_recalculate_report.R "
        "writes those values (copy of the Raw data sheet) in place of the manual opening in Excel."]})
    with pd.ExcelWriter(path) as writer:
        notes.to_excel(writer, sheet_name="Read me", index=False)
        table.to_excel(writer, sheet_name="Comparisons", index=False)
        pd.DataFrame(steps).to_excel(writer, sheet_name="Python steps", index=False)
        if r_tables:
            pd.concat(r_tables).to_excel(writer, sheet_name="R steps", index=False)
    if args.freeze:
        freeze(generated, ready, r_tables, manifest, years)
    bad = table[table["status"] != "OK"] if len(table) else table
    print(f"{len(table)} comparison(s), {len(bad)} unexplained, max |z| = "
          f"{table['z'].abs().max() if len(table) else float('nan'):.2f}: {path}")
    return 1 if len(bad) else 0


if __name__ == "__main__":
    sys.exit(main())
