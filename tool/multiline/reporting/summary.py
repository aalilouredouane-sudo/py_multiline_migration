"""Run summary: summary.xlsx."""

import math
from pathlib import Path

from multiline.inputs.checks import peril_status
from multiline.simulation.losses import TOTAL


def write_summary(path, run_log, perils, details, previous_year=None, yoy=None):
    """summary.xlsx: Perils (one row each), STEC (catfile, per column), Issues; YoY (one row per
    peril) when a previous year is set.

    details: {peril name: dict(frequency, events, catfile_events, catfile, stec, full_stec, tvar_200)};
    previous_year: PreviousYearInputs or None (its issues go to the Issues sheet);
    yoy: (rows, columns) of the YoY sheet (yoy_outputs.yoy_summary_rows) or None.
    """
    import pandas as pd

    peril_rows, stec_rows, issue_rows = [], [], []
    for name, (peril, log) in perils.items():
        info = details.get(name, {})
        total = info.get("stec", {}).get(TOTAL, (math.nan,) * 3)
        frequency = info.get("frequency")
        peril_rows.append({
            "peril": name,
            "status": peril_status(peril, log),
            "LoBs": len(peril.lobs) if peril else None,
            "frequency": frequency.distribution if frequency else None,
            "frequency mean": frequency.mean if frequency else None,
            "simulated events": info.get("events"),
            "catfile events": info.get("catfile_events"),
            "catfile": info.get("catfile"),
            "mean annual loss (catfile)": total[0],
            "AEP 200 (catfile)": total[1],
            "STEC (catfile)": total[2],
            "TVaR AEP 200 (catfile)": info.get("tvar_200", {}).get(TOTAL, {}).get("catfile"),
            "errors": len(log.errors),
            "warnings": len(log.warnings),
        })
        full, tvar = info.get("full_stec", {}), info.get("tvar_200", {})
        for column, values in info.get("stec", {}).items():
            full_values = full.get(column, (math.nan,) * 3)
            stec_rows.append({"peril": name, "column": column, "mean annual loss": values[0],
                              "AEP 200": values[1], "STEC": values[2],
                              "STEC full simulation": full_values[2],
                              "TVaR AEP 200": tvar.get(column, {}).get("catfile"),
                              "TVaR AEP 200 full simulation": tvar.get(column, {}).get("full")})
    logs = [("(run)", run_log), *((name, log) for name, (_, log) in perils.items())]
    if previous_year is not None:
        logs += [("(year-on-year)", previous_year.run_log), *((f"{name} (year-on-year)", log)
                                                              for name, log in previous_year.logs.items())]
    for owner, log in logs:
        for issue in log.issues:
            issue_rows.append({"peril": owner, "severity": issue.severity, "code": issue.code, "file": issue.file,
                               "location": issue.location, "message": issue.message, "hint": issue.hint})

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    sheets = {
        "Perils": pd.DataFrame(peril_rows),
        "STEC": pd.DataFrame(stec_rows, columns=["peril", "column", "mean annual loss", "AEP 200", "STEC",
                                                  "STEC full simulation", "TVaR AEP 200",
                                                  "TVaR AEP 200 full simulation"]),
        "Issues": pd.DataFrame(issue_rows, columns=["peril", "severity", "code", "file", "location", "message",
                                                    "hint"]),
    }
    if yoy is not None:
        rows, columns = yoy
        sheets["YoY"] = pd.DataFrame(rows, columns=columns)
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        for sheet, frame in sheets.items():
            frame.to_excel(writer, sheet_name=sheet, index=False)
            worksheet = writer.sheets[sheet]
            for cells in worksheet.columns:
                width = max(len(str(cell.value)) if cell.value is not None else 0 for cell in cells)
                worksheet.column_dimensions[cells[0].column_letter].width = min(60, max(10, width + 2))
            worksheet.freeze_panes = "A2"
    return path
