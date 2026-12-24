"""Excel result report of one peril: details/<peril>/result_report.xlsx.

Two sheets, in the style of the group's nuclear result report, and a third with a previous year:
  * Report: one page to read: header band, executive summary (STEC, AEP / OEP 200, TVaR AEP 200,
    mean annual loss), results summary of the total and every LoB, AEP / OEP and TVaR at the
    return periods of the R Result Report with its chart, inputs, calibration, backtests, checks;
  * Data: the detailed tables (AEP / OEP and TVaR of every column, full simulation and catfile;
    downsizing backtest; fitted laws; custom tables);
  * YoY (when a previous year is set): waterfall from N-1 to N of the line of business (or Total) and
    the figure (STEC, mean, AEP 200, OEP 200) chosen in two drop-down cells, figures of the total
    at every step, STEC of every LoB by step, what changed;
  * YoY data: the figures of every step and column, source of the waterfall.

Amounts of the Report sheet are in millions of the peril currency, as in the R and nuclear
reports; the Data sheet keeps full amounts.
"""

from pathlib import Path

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference, ScatterChart, Series
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from multiline.simulation.losses import TOTAL

NAVY = "2F3E6B"
ACCENT = "C0504D"
GREY = "7F7F7F"
MILLIONS = '#,##0.0;-#,##0.0;"-"'
AMOUNT = '#,##0;-#,##0;"-"'
RATIO = "0.0%"
COLUMNS = 12            # width of the bands (B to M)
FIRST_COLUMN = 2        # column B

HEADER_FONT = Font(bold=True, color="FFFFFF", size=10)
HEADER_FILL = PatternFill("solid", fgColor=NAVY)
NOTE_FONT = Font(size=8, color=GREY)

DEFINITIONS = [
    "AEP: aggregate exceedance probability (the sum of the losses of a year exceeds the amount with this "
    "probability, i.e. once every RP years on average).",
    "OEP: occurrence exceedance probability (the largest event loss of a year exceeds the amount once every RP "
    "years on average).",
    "STEC: short term economic capital = AEP at RP 200 minus the mean annual loss.",
    "TVaR (tail value at risk) at a return period: mean of the annual losses (AEP) or of the largest event losses "
    "of a year (OEP) at and beyond that return period, e.g. at RP 200 the mean of the worst 0.5 % of years.",
    "Figures of the ReMetrica catfile (downsized simulation), as in the R Result Report; the full simulation is "
    "given for comparison. LoB figures of the catfile carry the noise of a catfile-size sample "
    "(see docs/limitations.md).",
]


class _Sheet:
    """Writes rows from top to bottom on a worksheet."""

    def __init__(self, worksheet):
        self.ws = worksheet
        self.row = 2

    def cell(self, row, column, value, number_format=None, font=None, fill=None, wrap=False):
        cell = self.ws.cell(row=row, column=column, value=value)
        if number_format:
            cell.number_format = number_format
        if font:
            cell.font = font
        if fill:
            cell.fill = fill
        if wrap:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        return cell

    def band(self, title):
        """Navy section band across the page."""
        self.row += 1
        for column in range(FIRST_COLUMN, FIRST_COLUMN + COLUMNS):
            self.cell(self.row, column, None, fill=HEADER_FILL)
        self.cell(self.row, FIRST_COLUMN, title, font=HEADER_FONT, fill=HEADER_FILL)
        self.row += 2

    def title(self, text):
        self.cell(self.row, FIRST_COLUMN, text, font=Font(bold=True, size=11))
        self.row += 1

    def table(self, header, rows, formats=None):
        """Header in navy, then rows; formats: one number format per column (None = as is)."""
        formats = formats or [None] * len(header)
        for offset, name in enumerate(header):
            self.cell(self.row, FIRST_COLUMN + offset, name, font=HEADER_FONT, fill=HEADER_FILL, wrap=True)
        self.ws.row_dimensions[self.row].height = 30
        start = self.row + 1
        for values in rows:
            self.row += 1
            for offset, value in enumerate(values):
                font = HEADER_FONT if offset == 0 else None
                fill = HEADER_FILL if offset == 0 else None
                self.cell(self.row, FIRST_COLUMN + offset, value, formats[offset] if offset else None, font, fill)
        self.row += 2
        return start

    def note(self, text):
        self.cell(self.row, FIRST_COLUMN, text, font=NOTE_FONT)
        self.row += 1


def _millions(value):
    return None if value is None else value / 1e6


def _key_figures(sheet, report, unit):
    year = report["inputs"]["target_year"]
    for label, title, value in (("Short Term Economic Capital", f"FY{year} STEC", report["key"]["stec"]),
                                ("Aggregate Exceedance Probability", f"FY{year} 200y AEP", report["key"]["aep_200"]),
                                ("Occurrence Exceedance Probability", f"FY{year} 200y OEP", report["key"]["oep_200"]),
                                ("Tail Value at Risk", f"FY{year} 200y TVaR AEP", report["key"]["tvar_aep_200"]),
                                ("Average annual loss", f"FY{year} mean annual loss", report["key"]["mean"])):
        sheet.title(label)
        accent = Font(bold=True, color=ACCENT)
        sheet.cell(sheet.row, FIRST_COLUMN, title, font=accent)
        sheet.cell(sheet.row, FIRST_COLUMN + 4, _millions(value), MILLIONS, accent)
        sheet.cell(sheet.row, FIRST_COLUMN + 5, unit, font=accent)
        sheet.row += 2


def _return_period_chart(ws, first_row, rows, anchor, currency):
    chart = ScatterChart()
    chart.title = "AEP and OEP - catfile, total"
    chart.style = 13
    chart.x_axis.title = "Return period (years, log scale)"
    chart.y_axis.title = f"millions {currency}"
    chart.x_axis.scaling.logBase = 10
    chart.x_axis.scaling.min = 1
    chart.x_axis.majorGridlines = None
    chart.height, chart.width = 9, 16
    x_values = Reference(ws, min_col=FIRST_COLUMN, min_row=first_row, max_row=first_row + rows - 1)
    for offset, color in ((1, "257DE0"), (2, "F47230")):
        values = Reference(ws, min_col=FIRST_COLUMN + offset, min_row=first_row - 1, max_row=first_row + rows - 1)
        series = Series(values, x_values, title_from_data=True)
        series.marker.symbol = "none"
        series.graphicalProperties.line.solidFill = color
        series.graphicalProperties.line.width = 22000
        series.smooth = False
        chart.series.append(series)
    ws.add_chart(chart, anchor)


def _report_sheet(ws, report):
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 2
    for column in range(FIRST_COLUMN, FIRST_COLUMN + COLUMNS):
        ws.column_dimensions[get_column_letter(column)].width = 14
    ws.column_dimensions[get_column_letter(FIRST_COLUMN)].width = 22
    sheet = _Sheet(ws)
    inputs = report["inputs"]
    currency = inputs["currency_code"]
    unit = f"millions {currency}"

    header = [("ENTITY", inputs["entity"]), ("PERIL", inputs["peril"]), ("ZONE", inputs["zone"]),
              ("CURRENCY", currency), ("YEAR", inputs["target_year"]), ("STATUS", report["status"])]
    for offset, (label, value) in enumerate(header):
        column = FIRST_COLUMN + 2 * offset
        for row, text in ((sheet.row, label), (sheet.row + 1, value)):
            sheet.cell(row, column, text, font=HEADER_FONT, fill=HEADER_FILL)
            sheet.cell(row, column + 1, None, fill=HEADER_FILL)
    sheet.row += 2

    sheet.band("EXECUTIVE SUMMARY")
    _key_figures(sheet, report, unit)

    sheet.band("RESULTS SUMMARY")
    sheet.title(f"Results by column ({unit})")
    rows = []
    for item in report["stec"]:
        mean, aep_200, stec_value = item["catfile"]
        oep_200 = report["summary"][item["column"]]["OEP_catfile"][report["summary_return_periods"].index(200)]
        rows.append([item["column"], _millions(aep_200), _millions(mean), _millions(stec_value), _millions(oep_200),
                     _millions(item["tvar"][0]), _millions(item["full"][2])])
    sheet.table(["Column", "AEP 200", "Mean annual loss", "STEC", "OEP 200", "TVaR AEP 200", "STEC full simulation"],
                rows, [None, MILLIONS, MILLIONS, MILLIONS, MILLIONS, MILLIONS, MILLIONS])

    sheet.title(f"Return periods - total ({unit})")
    summary = report["summary"][TOTAL]
    rps = report["summary_return_periods"]
    first = sheet.table(["Return period", "AEP catfile", "OEP catfile", "AEP full simulation", "OEP full simulation",
                         "TVaR AEP catfile", "TVaR OEP catfile"],
                        [[rp, _millions(summary["AEP_catfile"][i]), _millions(summary["OEP_catfile"][i]),
                          _millions(summary["AEP_full"][i]), _millions(summary["OEP_full"][i]),
                          _millions(summary["TVaR_AEP_catfile"][i]), _millions(summary["TVaR_OEP_catfile"][i])]
                         for i, rp in enumerate(rps)],
                        [None] + [MILLIONS] * 6)
    _return_period_chart(ws, first, len(rps), f"{get_column_letter(FIRST_COLUMN + 8)}{first - 1}", currency)
    for text in DEFINITIONS:
        sheet.note(text)

    sheet.band("INPUTS")
    frequency = report.get("frequency", {})
    sheet.title(f"Frequency: {frequency.get('distribution', '')}, mean {frequency.get('mean', 0):g} events a year, "
                f"variance {frequency.get('variance', 0):g}")
    sheet.row += 1
    sheet.title(f"Lines of business ({currency})")
    sheet.table(["LoB", "Law", "Threshold", "RP1", "Loss RP1", "RP2", "Loss RP2", "PML", "Miss factor", "LoB frequency"],
                [[lob["name"], lob["law"], lob["threshold"], lob["rp1"], lob["loss1"], lob["rp2"], lob["loss2"],
                  lob["pml"], lob["miss_factor"], lob["frequency"]] for lob in report["lob_inputs"]],
                [None, None, AMOUNT, "0.##", AMOUNT, "0.##", AMOUNT, AMOUNT, RATIO, "0.00000"])
    correlation = report["correlation"]
    sheet.title("Correlation between LoBs (input; simulated in brackets)")
    simulated = correlation.get("simulated")
    sheet.table(["LoB", *correlation["names"]],
                [[name, *[(f"{value:.2f}" + (f" ({simulated[i][j]:.3f})" if simulated else ""))
                          for j, value in enumerate(row)]]
                 for i, (name, row) in enumerate(zip(correlation["names"], correlation["input"]))])

    sheet.band("CALIBRATION")
    sheet.title("Severity law used for each LoB (parameters)")
    laws = sorted({fit["law"] for lob in report["lobs"] for fit in lob["fits"]})
    rows = []
    for lob in report["lobs"]:
        remetrica = ", ".join(f"{key} {value:.6g}" for key, value in lob["remetrica"].items()
                              if key != "distribution" and value is not None)
        if lob["custom"]:
            remetrica = f"custom table ({len(lob['table']['loss'])} percentiles)"
        errors = {fit["law"]: fit["error"] if fit["ok"] else "failed" for fit in lob["fits"]}
        rows.append([lob["name"], lob["law"], remetrica, *[errors.get(law, "") for law in laws]])
    sheet.table(["LoB", "Law", "Parameters", *[f"Fitting error {law}" for law in laws]], rows)

    sheet.band("BACKTESTS")
    sheet.title(f"Simulated OEP against the scenarios ({currency})")
    sheet.table(["LoB", "Check", "Return period", "Target", "Simulated", "Gap", "95 % band low", "95 % band high"],
                [[row["lob"], row["check"], row["return_period"], row["target"], row["simulated"], row["gap"],
                  row["band_low"], row["band_high"]] for row in report["backtest"]],
                [None, None, "0.##", AMOUNT, AMOUNT, RATIO, AMOUNT, AMOUNT])
    sheet.note("Target: scenario loss (RP1, RP2) or exact OEP of the fitted law (RP 200, custom LoBs). The 95 % band "
               "is the Monte Carlo uncertainty of the simulated loss.")
    sheet.row += 1

    sheet.band("CHECKS")
    if report["issues"]:
        sheet.table(["Severity", "Code", "Message", "", "", "", "", "", "", "Hint"],
                    [[issue["severity"], issue["code"], issue["message"], "", "", "", "", "", "", issue["hint"]]
                     for issue in report["issues"]])
    else:
        sheet.note("No error and no warning.")


def _data_sheet(ws, report):
    sheet = _Sheet(ws)
    sheet.row = 1
    columns = report["columns"]
    sheet.title("AEP and OEP and their TVaR (catfile and full simulation) at about 130 return periods from 1 to 2,000, "
                "as in details/curves.csv")
    curve_keys = ("AEP", "OEP", "TVaR_AEP", "TVaR_OEP")
    header = ["Return period"] + [f"{curve.replace('_', ' ')} {kind} {column}" for column in columns
                                  for curve in curve_keys for kind in ("catfile", "full")]
    rps = report["chart_return_periods"]
    rows = []
    for i, rp in enumerate(rps):
        values = [rp]
        for column in columns:
            curves = report["curves"][column]
            values += [curves[f"{curve}_{kind}"][i] for curve in curve_keys for kind in ("catfile", "full")]
        rows.append(values)
    sheet.table(header, rows, [None] + [AMOUNT] * (len(header) - 1))

    sheet.title("Downsizing backtest: full simulation against catfile")
    sheet.table(["Column", "Curve", "Statistic", "Full simulation", "Catfile", "Gap"],
                [[row["column"], row["curve"], row["statistic"], row["full"], row["catfile"], row["gap"]]
                 for row in report["downsizing"]],
                [None, None, None, AMOUNT, AMOUNT, RATIO])

    sheet.title("Fitted laws")
    sheet.table(["LoB", "Law", "Used", "Status", "Method", "Fitting error", "Message"],
                [[lob["name"], fit["law"], "yes" if fit["chosen"] else "no", "ok" if fit["ok"] else "failed",
                  fit["method"], fit["error"], fit["message"]] for lob in report["lobs"] for fit in lob["fits"]])
    for lob in report["lobs"]:
        if lob["custom"]:
            sheet.title(f"Custom table {lob['name']}")
            sheet.table(["Percentile", "Loss"], [[p, loss] for p, loss in zip(lob["table"]["percentile"],
                                                                              lob["table"]["loss"])],
                        [None, AMOUNT])
    for column in range(1, len(header) + 2):
        ws.column_dimensions[get_column_letter(column)].width = 16


INCREASE_COLOR = "F47230"   # waterfall: an increase of the STEC (categorical slot 2 of the HTML report)
DECREASE_COLOR = "257DE0"   # a decrease (categorical slot 1 of the HTML report)
YOY_SHEET = "YoY"
YOY_DATA_SHEET = "YoY data"
YOY_FIGURES = (("stec", "STEC"), ("mean", "Mean annual loss"), ("aep_200", "AEP 200"), ("oep_200", "OEP 200"))
SELECT_FILL = PatternFill("solid", fgColor="FFF2CC")       # cell to choose in (yellow, as parameters.xlsx)


def _yoy_data_sheet(ws, yoy, unit):
    """Figures of every step and column, one block per figure, in millions. Returns ({figure: absolute range of
    its values}, absolute range of the column names)."""
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 2
    ws.column_dimensions[get_column_letter(FIRST_COLUMN)].width = 8
    ws.column_dimensions[get_column_letter(FIRST_COLUMN + 1)].width = 18
    columns, steps = yoy["columns"], yoy["steps"]
    for offset in range(len(columns)):
        ws.column_dimensions[get_column_letter(FIRST_COLUMN + 2 + offset)].width = 16
    sheet = _Sheet(ws)
    sheet.band(f"FIGURES OF EVERY STEP AND COLUMN ({unit}): source of the waterfall of sheet {YOY_SHEET}")
    first, last = get_column_letter(FIRST_COLUMN + 2), get_column_letter(FIRST_COLUMN + 1 + len(columns))
    ranges, header = {}, None
    for key, name in YOY_FIGURES:
        sheet.title(name)
        start = sheet.table(["Step", "Name"] + ["Total" if c == TOTAL else c for c in columns],
                            [[step["id"], step["name"]] + [_millions(step["figures"].get(c, {}).get(key)) for c in columns]
                             for step in steps],
                            [None, None] + [MILLIONS] * len(columns))
        ranges[key] = f"'{YOY_DATA_SHEET}'!${first}${start}:${last}${start + len(steps) - 1}"
        header = header or f"'{YOY_DATA_SHEET}'!${first}${start - 1}:${last}${start - 1}"
    sheet.note("A LoB absent at a step (removed at step 1, added at step 9) has no figure: 0 in the waterfall.")
    return ranges, header


def _waterfall_chart(ws, first_row, rows, anchor, title):
    chart = BarChart()
    chart.type = "col"
    chart.grouping = "stacked"
    chart.overlap = 100
    chart.gapWidth = 60
    chart.title = title
    chart.legend = None
    chart.y_axis.majorGridlines = None
    chart.height, chart.width = 10, 20
    chart.add_data(Reference(ws, min_col=FIRST_COLUMN + 2, max_col=FIRST_COLUMN + 5, min_row=first_row - 1,
                             max_row=first_row + rows - 1), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=FIRST_COLUMN, min_row=first_row, max_row=first_row + rows - 1))
    base, increase, decrease, total = chart.series
    base.graphicalProperties.noFill = True
    base.graphicalProperties.line.noFill = True
    for series, color in ((increase, INCREASE_COLOR), (decrease, DECREASE_COLOR), (total, NAVY)):
        series.graphicalProperties.solidFill = color
        series.graphicalProperties.line.solidFill = color
    ws.add_chart(chart, anchor)


def _selector(ws, row, label, value, choices):
    """Label and drop-down cell (yellow) at row; returns the absolute reference of the cell."""
    ws.cell(row=row, column=FIRST_COLUMN, value=label).font = Font(bold=True)
    cell = ws.cell(row=row, column=FIRST_COLUMN + 1, value=value)
    cell.fill, cell.font = SELECT_FILL, Font(bold=True)
    validation = DataValidation(type="list", formula1=choices, allow_blank=False, showErrorMessage=True,
                                errorTitle="Invalid value", error="Choose a value from the drop-down list.")
    validation.add(cell)
    ws.add_data_validation(validation)
    return f"${get_column_letter(FIRST_COLUMN + 1)}${row}"


def _figure_formula(ranges, header, column_cell, figure_cell, index):
    """Excel formula of the chosen figure of the chosen column at the step of the given index in sheet YoY data
    (0 when the column has no figure at that step)."""
    figures = ",".join(f'"{name}"' for _, name in YOY_FIGURES)
    blocks = ",".join(ranges[key] for key, _ in YOY_FIGURES)
    return (f"=IFERROR(INDEX(CHOOSE(MATCH({figure_cell},{{{figures}}},0),{blocks}),{index + 1},"
            f"MATCH({column_cell},{header},0)),0)")


def _yoy_sheet(ws, report, data_ranges):
    yoy = report["yoy"]
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 2
    for column in range(FIRST_COLUMN, FIRST_COLUMN + 16):
        ws.column_dimensions[get_column_letter(column)].width = 14
    ws.column_dimensions[get_column_letter(FIRST_COLUMN)].width = 22
    sheet = _Sheet(ws)
    unit = f"millions {report['inputs']['currency_code']}"
    sheet.band(f"YEAR-ON-YEAR ANALYSIS - previous year {yoy.get('previous') or 'not matched'} to N")
    steps = yoy["steps"]
    if not steps:
        sheet.note("No year-on-year analysis for this peril: see the problems below and logs/input_checks.csv.")
    else:
        ranges, header = data_ranges
        column_cell = _selector(ws, sheet.row, "Line of business", "Total", f"={header}")
        figure_cell = _selector(ws, sheet.row + 1, "Figure", "STEC",
                                '"' + ",".join(name for _, name in YOY_FIGURES) + '"')
        sheet.row += 2
        sheet.note("Choose the line of business (or Total) and the figure in the drop-down lists of the yellow cells: the waterfall follows "
                   f"(figures of every step and column: sheet {YOY_DATA_SHEET}).")
        sheet.row += 1
        sheet.title(f"Waterfall from N-1 to N of the chosen line of business and figure ({unit})")
        bars = yoy["waterfall"]
        names = ["label", "effect", "base", "increase", "decrease", "total", "figure"]
        col = {name: get_column_letter(FIRST_COLUMN + offset) for offset, name in enumerate(names)}
        first = sheet.table(["Step", "Effect or figure", "Base", "Increase", "Decrease", "Total",
                             "Figure after the step"],
                            [[bar["label"] if bar["kind"] == "total" else f"{bar['step']} {bar['label']}"]
                             for bar in bars])
        for n, bar in enumerate(bars):
            r, figure = first + n, f"{col['figure']}{first + n}"
            # bar n shows step n (the last bar, N, repeats the last step)
            cells = {"figure": _figure_formula(ranges, header, column_cell, figure_cell, min(n, len(steps) - 1))}
            if bar["kind"] == "total":
                cells.update(effect=f"={figure}", base=0, increase=0, decrease=0, total=f"={figure}")
            else:
                previous = f"{col['figure']}{r - 1}"
                cells.update(effect=f"={figure}-{previous}", base=f"=MIN({previous},{figure})",
                             increase=f"=MAX({col['effect']}{r},0)", decrease=f"=MAX(-{col['effect']}{r},0)", total=0)
            for key, content in cells.items():
                cell = ws[f"{col[key]}{r}"]
                cell.value, cell.number_format = content, MILLIONS
        _waterfall_chart(ws, first, len(bars), f"{get_column_letter(FIRST_COLUMN + 8)}{first - 2}",
                         f"N-1 to N, chosen line of business and figure ({unit})")
        sheet.row = max(sheet.row, first + 20)
        for text in yoy["notes"]:
            sheet.note(text)
        sheet.note(f"Steps computed: {' '.join(yoy['computed']) or 'none'}; {yoy['seconds']:.1f} s. A step that "
                   "switches nothing is not computed: its effect is exactly 0.")

        sheet.band("STEPS - TOTAL")
        rps = [rp for rp, _ in steps[0]["total_aep"] if rp != 200]
        header_row = ["Step", "Name", "Computed", "STEC", "Effect on STEC", "Mean annual loss", "AEP 200", "OEP 200",
                      "Diversification benefit"] + [f"AEP {rp}" for rp in rps]
        table, before = [], None
        for step in steps:
            total = step["figures"].get(TOTAL, {})
            aep = dict((rp, value) for rp, value in step["total_aep"])
            effect = None if before is None else total.get("stec", 0.0) - before
            table.append([step["id"], step["name"], step["computed"], _millions(total.get("stec")), _millions(effect),
                          _millions(total.get("mean")), _millions(total.get("aep_200")),
                          _millions(total.get("oep_200")), _millions(step["diversification"])]
                         + [_millions(aep.get(rp)) for rp in rps])
            before = total.get("stec", 0.0)
        sheet.table(header_row, table, [None, None, None] + [MILLIONS] * (len(header_row) - 3))

        sheet.band("STEC BY LOB AND STEP")
        columns = yoy["columns"]
        sheet.table(["Step", "Name"] + ["Total" if c == TOTAL else c for c in columns],
                    [[step["id"], step["name"] + (" *" if step["noisy"] else "")]
                     + [_millions(step["figures"].get(c, {}).get("stec")) for c in columns] for step in steps],
                    [None, None] + [MILLIONS] * len(columns))
        sheet.note("* " + yoy["notes"][0])
        sheet.note("A LoB absent at a step (removed at step 1, added at step 9) has no figure.")

        sheet.band("WHAT CHANGED")
        changes = [[step["id"], change["lob"] or "(peril)", change["item"], change["previous"], change["current"]]
                   for step in steps for change in step["changes"]]
        if changes:
            sheet.table(["Step", "LoB", "Item", "N-1", "N"], changes)
        else:
            sheet.note("No input changed: N-1 and N have the same inputs.")
    if yoy["issues"]:
        sheet.band("YEAR-ON-YEAR CHECKS")
        sheet.table(["Severity", "Code", "Message", "Hint"],
                    [[i["severity"], i["code"], i["message"], i["hint"]] for i in yoy["issues"]])


def write_excel_report(path, report):
    """Write details/<peril>/result_report.xlsx for a downsized peril."""
    workbook = Workbook()
    _report_sheet(workbook.active, report)
    workbook.active.title = "Report"
    _data_sheet(workbook.create_sheet("Data"), report)
    if report.get("yoy") is not None:
        yoy_sheet = workbook.create_sheet(YOY_SHEET)
        data = None
        if report["yoy"]["steps"]:
            data = _yoy_data_sheet(workbook.create_sheet(YOY_DATA_SHEET), report["yoy"],
                                   f"millions {report['inputs']['currency_code']}")
        _yoy_sheet(yoy_sheet, report, data)
    workbook.calculation.fullCalcOnLoad = True      # the YoY waterfall is made of formulas
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    return path

