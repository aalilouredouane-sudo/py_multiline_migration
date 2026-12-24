"""Year-on-year analysis: the outputs of the steps (docs/yoy.md section 6).

* <peril>/yoy/yoy.csv: one row per step and column (total, LoBs): figures and effects;
* <peril>/yoy/yoy_changes.csv: what changed at each step, LoB by LoB, N-1 and N values;
* yoy_report(): the content of the YoY sheet of result_report.xlsx, of the YoY tab of report.html
  and of the YoY sheet of summary.xlsx (JSON-ready).

The effect of a step is its figure minus that of the step before; the effects add up from the N-1
recomputed figure to the N figure (checked at run time, yoy.check_sum).
"""

import math

from multiline.common.layout import YOY_CHANGES_FILE, YOY_DIR, YOY_FILE
from multiline.reporting.tables import r_number, write_csv
from multiline.simulation.losses import TOTAL
from multiline.yoy.steps import INDICATORS, PUBLISHED, REPORTED_RETURN_PERIODS, STEPS

INDICATOR_NAMES = {"mean": "mean annual loss", "aep_200": "AEP 200", "oep_200": "OEP 200", "stec": "STEC"}

# Steps whose LoB figures carry Monte Carlo noise: removing, adding or re-correlating LoBs changes the
# correlated draws of the other LoBs (Cholesky factor, docs/limitations.md). Read them on the total.
NOISY_STEPS = ("1", "8", "9")
NOTES = {
    "noise": "LoB figures at steps 1, 8 and 9 contain Monte Carlo noise: removing, adding or re-correlating LoBs "
             "changes the correlated draws of the other LoBs (see the limitations). Read these steps on the total.",
    "frequency": "Frequency (step 2): the severity of a fitted LoB is calibrated given the frequency, so a frequency "
                 "change is largely offset by its recalibration; on a custom LoB it is not.",
    "method": "Method (step 0b): the N-1 figures recomputed by this tool with the N-1 inputs and run settings, minus "
              "the published N-1 figures (catfile of the previous year run).",
    "deferred": "A switch giving a mix of N-1 and N inputs that is not valid is made at the next step (\"deferred\" "
                "in what changed).",
}

FIGURE_HEADER = (["step", "step name", "computed", "column"] + [INDICATOR_NAMES[i] for i in INDICATORS]
                 + [f"effect on {INDICATOR_NAMES[i]}" for i in INDICATORS]
                 + [f"total AEP {rp}" for rp in REPORTED_RETURN_PERIODS]
                 + ["diversification benefit", "simulated years", "catfile years", "seconds", "LoBs recalibrated",
                    "LoBs resimulated"])
CHANGE_HEADER = ["step", "step name", "LoB", "item", "N-1 value", "N value", "note"]


def computed_label(step):
    if step.step is PUBLISHED:
        return "published"
    return "yes" if step.computed else "no"


def result_columns(result):
    """Total first, then the LoBs in the order of the steps (N-1 LoBs removed at step 1 included)."""
    columns = [TOTAL]
    for step in result.steps:
        columns += [name for name in step.figures if name not in columns]
    return columns


def figure_rows(result):
    """Rows of yoy.csv. A LoB absent at a step (removed, not yet added) has no figures; its effect is
    counted from 0 at the step that removes or adds it."""
    rows = []
    columns = result_columns(result)
    for n, step in enumerate(result.steps):
        before = result.steps[n - 1] if n else None
        for column in columns:
            present = column in step.figures
            figures = [step.figures[column][i] if present else None for i in INDICATORS]
            if before is None or not (present or column in before.figures):
                effects = [None] * len(INDICATORS)
            else:
                effects = [step.value(column, i) - before.value(column, i) for i in INDICATORS]
            total = column == TOTAL
            rows.append([step.step.id, step.step.name, computed_label(step), column, *figures, *effects,
                         *(step.total_aep.get(rp) if total else None for rp in REPORTED_RETURN_PERIODS),
                         step.diversification if total else None,
                         step.simulated_years or None, step.catfile_years or None,
                         round(step.seconds, 3) if total and step.computed else None,
                         " ".join(step.recalibrated) if total else None,
                         " ".join(step.resimulated) if total else None])
    return rows


def change_text(value):
    """Value of a Change as text: numbers in full precision, tuples joined with " / "."""
    if value is None:
        return ""
    if isinstance(value, float):
        return r_number(value)
    if isinstance(value, tuple):
        return " / ".join(change_text(v) for v in value)
    return str(value)


def display_text(value):
    """Value of a Change for the reports: amounts with thousands separators, other numbers short."""
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:,.0f}" if abs(value) >= 1000 else f"{value:g}"
    if isinstance(value, tuple):
        return " / ".join(display_text(v) for v in value)
    return str(value)


def change_rows(result):
    """Rows of yoy_changes.csv; a step without change has no row."""
    return [[step.step.id, step.step.name, change.lob, change.item, change_text(change.previous),
             change_text(change.current), change.note]
            for step in result.steps for change in step.changes]


def write_yoy(folder, result):
    """Write <peril>/yoy/yoy.csv and yoy_changes.csv. Returns the folder."""
    folder = folder / YOY_DIR
    write_csv(folder / YOY_FILE, FIGURE_HEADER, figure_rows(result))
    write_csv(folder / YOY_CHANGES_FILE, CHANGE_HEADER, change_rows(result))
    return folder


# ------------------------------------------------------------------------------------ waterfall

def waterfall(result, column=TOTAL, indicator="stec"):
    """Bars of the waterfall N-1 -> N: [{label, step, kind ("total" or "effect"), value, start, end}].

    The first bar is the published N-1 figure when known (the method effect follows), else the N-1
    recomputed figure; then one bar per step; the last bar is the N figure. A step that switches
    nothing has a bar of 0 (the steps are always all shown, in the same order)."""
    bars = []
    steps = result.steps
    first = steps[0]
    bars.append({"label": "N-1 published" if first.step is PUBLISHED else "N-1 recomputed", "step": first.step.id,
                 "kind": "total", "value": first.value(column, indicator), "start": 0.0,
                 "end": first.value(column, indicator)})
    level = first.value(column, indicator)
    for before, after in zip(steps, steps[1:]):
        effect = after.value(column, indicator) - before.value(column, indicator)
        label = "Method" if after.step.id == "0b" else after.step.name
        bars.append({"label": label, "step": after.step.id, "kind": "effect", "value": effect, "start": level,
                     "end": level + effect, "computed": after.computed})
        level += effect
    last = steps[-1]
    bars.append({"label": "N", "step": "N", "kind": "total", "value": last.value(column, indicator), "start": 0.0,
                 "end": last.value(column, indicator)})
    return bars


# ------------------------------------------------------------------------------------ report content

def _clean(value):
    return None if value is None or (isinstance(value, float) and not math.isfinite(value)) else value


def yoy_report(result):
    """JSON-ready content of the YoY sheet and tab of a peril."""
    columns = result_columns(result)
    steps = []
    for step in result.steps:
        steps.append({
            "id": step.step.id, "name": step.step.name, "computed": computed_label(step),
            "figures": {column: {i: _clean(values[i]) for i in INDICATORS} for column, values in step.figures.items()},
            "total_aep": [[rp, _clean(step.total_aep.get(rp))] for rp in REPORTED_RETURN_PERIODS],
            "diversification": _clean(step.diversification),
            "simulated_years": step.simulated_years or None, "catfile_years": step.catfile_years or None,
            "seconds": round(step.seconds, 3), "recalibrated": list(step.recalibrated),
            "resimulated": list(step.resimulated), "noisy": step.step.id in NOISY_STEPS,
            "changes": [{"lob": c.lob, "item": c.item, "previous": display_text(c.previous),
                         "current": display_text(c.current), "note": c.note} for c in step.changes]})
    published = result.steps[0].step is PUBLISHED
    return {
        "previous": result.previous_name,
        "seconds": round(result.seconds, 3),
        "published": published,
        "columns": columns,
        "steps": steps,
        "waterfall": waterfall(result),
        "computed": [step.step.id for step in result.steps if step.computed],
        "notes": [NOTES["noise"], NOTES["frequency"]] + ([NOTES["method"]] if published else []) + [NOTES["deferred"]],
    }


def yoy_summary_rows(perils, details, previous_year):
    """Rows of the YoY sheet of summary.xlsx: one per peril with a previous year, total STEC of N-1
    published, method effect, effect of each step, N; status of the analysis."""
    rows = []
    for name in perils:
        if name not in previous_year.logs:
            continue
        log = previous_year.logs[name]
        result = details.get(name, {}).get("yoy")
        matched = previous_year.perils.get(name)
        row = {"peril": name, "previous year peril": matched.name if matched else None,
               "status": "ERROR" if log.has_errors else "WARNING" if log.warnings else "OK"}
        if result is not None:
            first = result.steps[0]
            row["N-1 published STEC"] = first.value(TOTAL, "stec") if first.step is PUBLISHED else None
            for step_id, effect in result.effects():
                row["method effect" if step_id == "0b" else f"step {step_id}"] = effect
            row["N-1 recomputed STEC"] = result.step("0b").value(TOTAL, "stec")
            row["N STEC"] = result.steps[-1].value(TOTAL, "stec")
            row["steps computed"] = " ".join(step.step.id for step in result.steps if step.computed)
            row["seconds"] = round(result.seconds, 3)
        row["problems"] = "; ".join(f"[{issue.code}] {issue.message}" for issue in log.issues) or None
        rows.append(row)
    columns = (["peril", "previous year peril", "status", "N-1 published STEC", "method effect", "N-1 recomputed STEC"]
               + [f"step {step.id}" for step in STEPS[1:]] + ["N STEC", "steps computed", "seconds", "problems"])
    return rows, columns
