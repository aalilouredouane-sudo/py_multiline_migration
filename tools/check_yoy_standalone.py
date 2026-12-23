"""Check every year-on-year step against a standalone run of its inputs.

    python tools/check_yoy_standalone.py <N input folder> <new folder> [--workers N]

The N input folder has a previous year input folder in its Run sheet. For every peril, the steps of
the year-on-year analysis are computed as in a run; then, for every computed step, the inputs of
the step (mix of N-1 and N inputs) are written as an ordinary input folder and run by the tool on
their own, with the run settings of the step. The figures of that standalone run (read in its
catfile, as the published figures of step 0a) must be those of the step: same simulated losses,
same catfile, same mean, AEP and STEC for the total and each LoB. Until step 8 the renamed LoBs are
written under their N-1 names, as the analysis simulates them.

Writes, in <new folder> (which must not exist; the N folder is only read):

    states/<step>/          input folder of the step: parameters.xlsx (run settings of the step)
                            and one folder per peril whose step is computed
    outputs/<step>/         standalone run of that folder
    standalone_check.csv    one row per peril, step, column and indicator: step figure, standalone
                            figure, relative gap, status (OK when the gap is at most 1e-9: the
                            catfile file keeps 15 significant digits)

Exit code 1 when a figure differs or a standalone run fails.
"""

import argparse
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from multiline.checks import catfile_name  # noqa: E402
from multiline.inputs import load_perils, read_parameters, read_run_settings  # noqa: E402
from multiline.issues import IssueLog  # noqa: E402
from multiline.outputs import CATFILE_DIR  # noqa: E402
from multiline.pipeline import find_peril_dirs, run  # noqa: E402
from multiline.workbooks import FOLDER_KEY, PARAMETERS_FILE, build_parameters_workbook, read_parameters_workbook  # noqa: E402,E501
from multiline.yoy import YoyError, read_catfile, run_yoy, step_figures  # noqa: E402
from multiline.yoy_inputs import load_previous_year  # noqa: E402
from generate_previous_year_inputs import write_peril_files, write_table  # noqa: E402

STATES, OUTPUTS, CHECK = "states", "outputs", "standalone_check.csv"
CHECK_HEADER = ["peril", "step", "column", "indicator", "step figure", "standalone figure", "relative gap", "status"]
INDICATORS = ("mean", "aep_200", "oep_200", "stec")
TOLERANCE = 1e-9            # relative; the catfile file keeps 15 significant digits


def year_on_year(source):
    """({peril: YoyResult}, {peril: {N-1 name: N name} of the renamed LoBs}, {peril: problem}) of the N
    folder, computed as in a run."""
    log = IssueLog()
    workbook = read_parameters(source, log)
    settings = read_run_settings(source, log, workbook)
    perils = load_perils(source, find_peril_dirs(source), settings, workbook, log)
    if log.has_errors or any(peril is None or peril_log.has_errors for peril, peril_log in perils.values()):
        raise SystemExit("the N folder has errors: run it first and fix them")
    previous_year = load_previous_year(settings, perils, source)
    if previous_year is None:
        raise SystemExit("no previous year input folder in the Run sheet of the N folder")
    results, renamed, problems = {}, {}, {}
    for name, (peril, _) in perils.items():
        previous = previous_year.perils.get(name)
        if previous is None:
            problems[name] = "no previous year peril"
            continue
        try:
            renamed[name] = {old: n for n, old in previous.renamed.items()}
            results[name] = run_yoy(previous, peril, (previous.simulated_years, previous.catfile_years),
                                    (settings.simulated_years, settings.catfile_years), None, IssueLog())
        except YoyError as error:
            problems[name] = str(error)
    return results, renamed, problems


def write_states(source, target, results):
    """Write one input folder per computed step: {step id: [peril names]}."""
    run_values, rows = read_parameters_workbook(source / PARAMETERS_FILE)
    rows = {row[FOLDER_KEY]: row for _, row in rows}
    folders = {}
    for name, result in results.items():
        for step in result.steps:
            if not step.computed or step.step.id == "0a":
                continue
            inputs = step.inputs
            key = (step.step.id, step.simulated_years, step.catfile_years)
            folders.setdefault(key, []).append(name)
            order = inputs.catfile_lob_names
            write_peril_files(target / STATES / step.step.id / name, inputs.lobs, order, inputs.correlation,
                              name=name)
            row = {k: v for k, v in rows[name].items() if v is not None}
            row.update(frequency_mean=inputs.parameters.frequency_mean,
                       frequency_variance=inputs.parameters.frequency_variance)
            folders.setdefault(("rows",) + key, []).append(row)
    written = {}
    for key, names in folders.items():
        if key[0] == "rows":
            continue
        step_id, simulated_years, catfile_years = key
        if step_id in written:
            raise SystemExit(f"step {step_id}: perils with different run settings (not handled)")
        values = {k: v for k, v in run_values.items() if v is not None}
        values.pop("previous_year_inputs", None)
        values.pop("previous_year_outputs", None)
        values.update(run_name=f"state_{step_id}", simulated_years=simulated_years, catfile_years=catfile_years,
                      plots="No")
        build_parameters_workbook(target / STATES / step_id / PARAMETERS_FILE, values, folders[("rows",) + key])
        written[step_id] = names
    return written


def compare(name, step, catfile_path, renamed):
    """Rows of standalone_check.csv for one peril and step (renamed: {N-1 name: N name}; before step 9
    the renamed LoBs are simulated, hence written, under their N-1 names)."""
    if not catfile_path.is_file():
        return [[name, step.step.id, "", "", "", "", "", "DIFFERENCE: no catfile in the standalone run"]]
    names = renamed if step.step.id != "9" else None
    figures, total_aep, _ = step_figures(read_catfile(catfile_path, step.catfile_years, names))
    rows = []
    columns = list(step.figures)
    if sorted(figures) != sorted(columns):
        rows.append([name, step.step.id, "", "", "", "", "", f"DIFFERENCE: columns {sorted(figures)}"])
    for column in columns:
        for indicator in INDICATORS:
            expected = step.figures[column][indicator]
            actual = figures.get(column, {}).get(indicator, math.nan)
            gap = abs(actual - expected) / max(abs(expected), 1.0)
            rows.append([name, step.step.id, column, indicator, expected, actual, gap,
                         "OK" if gap <= TOLERANCE else "DIFFERENCE"])
    for period, expected in step.total_aep.items():
        actual = total_aep.get(period, math.nan)
        gap = abs(actual - expected) / max(abs(expected), 1.0)
        rows.append([name, step.step.id, "Total_Loss", f"aep_{period}", expected, actual, gap,
                     "OK" if gap <= TOLERANCE else "DIFFERENCE"])
    return rows


def check_standalone(source, target, workers=None):
    """Write and run the step folders, compare. Returns the exit code (0: every figure matches)."""
    source, target = Path(source).resolve(), Path(target).resolve()
    if target.exists():
        raise SystemExit(f"{target} already exists: choose a new folder (nothing is overwritten).")
    if target == source or source in target.parents or target in source.parents:
        raise SystemExit("the new folder must be outside the N input folder (and not contain it)")
    results, renamed, problems = year_on_year(source)
    target.mkdir(parents=True)
    written = write_states(source, target, results)
    rows = [[name, "", "", "", "", "", "", f"DIFFERENCE: no year-on-year analysis ({problem})"]
            for name, problem in problems.items()]
    for step_id, names in written.items():
        outputs = target / OUTPUTS / step_id
        code = run(target / STATES / step_id, output_dir=outputs, workers=workers)
        if code != 0:
            rows.append(["", step_id, "", "", "", "", "", f"DIFFERENCE: standalone run exit code {code}"])
        for name in names:
            step = results[name].step(step_id)
            rows += compare(name, step, outputs / name / CATFILE_DIR / catfile_name(step.inputs.parameters),
                            renamed[name])
    write_table(target / CHECK, CHECK_HEADER, rows)
    differences = [row for row in rows if row[-1] != "OK"]
    gaps = [row[6] for row in rows if row[-1] == "OK"]
    steps = sum(len(names) for names in written.values())
    print(f"{steps} step(s) of {len(results)} peril(s) run standalone; {len(rows) - len(differences)} figure(s) OK "
          f"(largest relative gap {max(gaps, default=0.0):.1e}), {len(differences)} difference(s): {target / CHECK}")
    for row in differences[:20]:
        print("  " + " | ".join(str(cell) for cell in row))
    return 1 if differences else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path, help="N input folder with a previous year folder (read only)")
    parser.add_argument("target", type=Path, help="new folder (must not exist)")
    parser.add_argument("--workers", type=int, default=None, help="perils simulated at once")
    args = parser.parse_args(argv)
    return check_standalone(args.source, args.target, args.workers)


if __name__ == "__main__":
    sys.exit(main())
