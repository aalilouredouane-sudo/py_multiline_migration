"""Year-on-year analysis, phase Y1: inputs of the previous year (docs/yoy.md)."""

import csv
import tempfile
import unittest
from pathlib import Path

import numpy as np

from multiline.inputs import load_perils, read_parameters, read_run_settings
from multiline.issues import IssueLog
from multiline.legacy import convert_legacy_inputs
from multiline.pipeline import find_peril_dirs, run
from multiline.yoy_inputs import MAPPING_FILE, load_previous_year
from multiline.workbooks import FOLDER_KEY
from tests.builders import (BASE_CUSTOM, BASE_LOBS, BASE_PARAMETERS, modified_lobs, update_parameters_workbook,
                            write_csv, write_peril, write_run_settings)
from tests.evidence import TraceableTestCase
from tests.test_inputs import peril_signature

SMALL_RUN = {"simulated_years": 2_000, "catfile_years": 1_000, "plots": "No"}


def load_folder(folder, previous=None):
    """(settings, perils) of an input folder, as the pipeline reads them; previous: previous year folder."""
    log = IssueLog()
    workbook = read_parameters(folder, log)
    settings = read_run_settings(folder, log, workbook)
    if previous is not None:
        settings.previous_year_inputs = Path(previous)
    return settings, load_perils(folder, find_peril_dirs(folder), settings, workbook, log)


def write_nested_peril(inputs_dir, folder, parameters=None):
    """A peril in a sub-folder (e.g. France/Aviation), listed in the parameters.xlsx of inputs_dir."""
    write_peril(Path(inputs_dir) / folder, parameters=parameters, listed=False)
    update_parameters_workbook(inputs_dir, peril_row={FOLDER_KEY: folder, **BASE_PARAMETERS, **(parameters or {})})


def write_previous_peril(folder, parameters=None, **options):
    """A peril of the previous year (target year 2026, N being 2027)."""
    return write_peril(folder, parameters={"target_year": 2026, **(parameters or {})}, **options)


def renamed_lobs(renames, lobs=None):
    """BASE_LOBS (or lobs) with some LoBs renamed ({old: new})."""
    return {renames.get(name, name): lob for name, lob in (lobs or BASE_LOBS).items()}


class TestPreviousYearInputs(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.current = self.root / "inputs_2027"
        self.previous = self.root / "inputs_2026"

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def previous_year(self, previous=None):
        settings, perils = load_folder(self.current, previous or self.previous)
        for name, (peril, log) in perils.items():
            self.check_equal(f"N peril {name}: no input error", [i.describe() for i in log.errors], [])
        return perils, load_previous_year(settings, perils, self.current)

    def codes(self, result, name, severity=None):
        return result.logs[name].codes(severity)

    def test_current_format(self):
        """[YOY-001] The previous year folder is read in the current format

        Purpose: the N-1 inputs of the year-on-year analysis are those of the previous run, read
            by the same readers and checks as the N inputs.
        Source: docs/yoy.md section 4 (previous year folder in the Run sheet, current format).
        Expected: each N peril matched with its N-1 peril (folders named differently), the N-1
            inputs identical to a direct reading of the N-1 folder, the N-1 run settings
            (200,000 / 10,000 years) kept for step 0b, no rename, unit factor 1, no issue; the
            folder given relative to the N input folder is found; an N-1 target year not before
            the N one gives a YOY-TARGET-YEAR warning only.
        """
        write_peril(self.current / "Aviation", custom=BASE_CUSTOM)
        write_peril(self.current / "Marine", parameters={"peril": "Marine"})
        write_run_settings(self.current, {"previous_year_inputs": "../inputs_2026"})
        write_previous_peril(self.previous / "aviation_2026", custom=BASE_CUSTOM,
                    lobs=modified_lobs(Hull={"loss1": 6e6}))
        write_previous_peril(self.previous / "marine_2026", parameters={"peril": "Marine", "frequency_mean": 0.2,
                                                               "frequency_variance": 0.3})
        write_run_settings(self.previous, {"simulated_years": 200_000, "catfile_years": 10_000})

        settings, perils = load_folder(self.current)
        self.check_equal("previous year folder resolved", settings.previous_year_inputs, self.previous.resolve())
        result = load_previous_year(settings, perils, self.current)
        _, previous = load_folder(self.previous)
        self.check_equal("matches", {name: p.name for name, p in result.perils.items()},
                         {"Aviation": "aviation_2026", "Marine": "marine_2026"})
        for name, previous_name in (("Aviation", "aviation_2026"), ("Marine", "marine_2026")):
            matched = result.perils[name]
            self.check_true(f"{name}: N-1 inputs as read directly",
                            peril_signature(matched.peril) == peril_signature(previous[previous_name][0]))
            self.check_equal(f"{name}: N-1 run settings", (matched.simulated_years, matched.catfile_years),
                             (200_000, 10_000))
            self.check_equal(f"{name}: renamed LoBs", matched.renamed, {})
            self.check_equal(f"{name}: unit factor", matched.unit_factor, 1.0)
            self.check_equal(f"{name}: issues", [i.describe() for i in result.logs[name].issues], [])
        self.check_equal("N-1 Hull loss RP1", result.perils["Aviation"].peril.lobs["Hull"].scenario.loss_1, 6e6)
        self.check_equal("run issues: no output folder only", result.run_log.codes(), {"YOY-PUBLISHED"})
        self.check_true("no error", not result.has_errors)

        write_peril(self.previous / "marine_2026", parameters={"peril": "Marine"})  # target year 2027 as N
        _, result = self.previous_year()
        self.check_equal("N-1 target year not before N", self.codes(result, "Marine"), {"YOY-TARGET-YEAR"})
        self.check_true("still matched", "Marine" in result.perils)

    def test_converted_legacy_folder(self):
        """[YOY-002] An R input folder converted once to the current format serves as previous year

        Purpose: the first year-on-year analysis compares with the last R run; the year-on-year
            code knows only the current format, the R input folder being converted once by the
            migration tool (no R-specific code in the package, decision of 2026-12-23).
        Source: docs/yoy.md section 4; tools/convert_legacy_inputs.py (multiline.legacy); R legacy
            user_choice variables simulation_size and simulation_catfile.
        Expected: the legacy folder given as it is -> YOY-FOLDER error pointing to the conversion
            tool, no year-on-year; a legacy peril folder not listed in a current parameters.xlsx ->
            not used (YOY-FOLDER), YOY-PREVIOUS-INPUTS; once converted: matched, same inputs as
            the same peril written in the current format, run settings of the R run (500,000 /
            25,000 years) taken from the converted Run sheet, no issue.
        """
        write_peril(self.current / "Aviation")
        write_run_settings(self.current)
        legacy = self.root / "r_inputs_2026"
        write_previous_peril(legacy / "Aviation", legacy=True,
                             legacy_extra={"simulation_size": 500_000, "simulation_catfile": 25_000})

        _, result = self.previous_year(legacy)
        errors = [i for i in result.run_log.errors if i.code == "YOY-FOLDER"]
        self.check_true("legacy folder refused", errors and "convert_legacy_inputs" in errors[0].hint,
                        "; ".join(i.describe() for i in result.run_log.issues))
        self.check_equal("legacy folder: no year-on-year", result.perils, {})

        write_run_settings(legacy)  # current parameters.xlsx, the peril left in the legacy format
        _, result = self.previous_year(legacy)
        self.check_equal("unlisted legacy peril: run", result.run_log.codes("ERROR"), {"YOY-PREVIOUS-INPUTS"})
        self.check_equal("unlisted legacy peril: not used", result.previous["Aviation"][1].codes("ERROR"),
                         {"YOY-FOLDER"})
        (legacy / "parameters.xlsx").unlink()

        convert_legacy_inputs(legacy, self.previous)
        write_previous_peril(self.root / "current_format" / "Aviation")
        _, result = self.previous_year()
        matched = result.perils["Aviation"]
        _, reference = load_folder(self.root / "current_format")
        self.check_equal("converted N-1 format", matched.peril.input_format, "current")
        self.check_true("same inputs as the current format",
                        peril_signature(matched.peril) == peril_signature(reference["Aviation"][0]))
        self.check_equal("N-1 run settings", (matched.simulated_years, matched.catfile_years), (500_000, 25_000))
        self.check_equal("run issues: no output folder only", result.run_log.codes(), {"YOY-PUBLISHED"})
        self.check_equal("N peril issues", self.codes(result, "Aviation"), set())

    def test_unusable_previous_year_folder(self):
        """[YOY-003] Missing or unreadable previous year folder: clear message, the N run goes on

        Purpose: a problem with the previous year inputs must never stop or change the N run.
        Source: docs/yoy.md (the N outputs are identical with or without year-on-year analysis).
        Expected: missing folder, folder without peril (parameters.xlsx only) -> YOY-FOLDER error (run log and every N
            peril); N-1 peril with an input error -> YOY-PREVIOUS-INPUTS error, its errors in
            input_checks.csv as peril "previous year/<folder>", and the N peril without N-1
            gets YOY-PERIL-MATCH; in the full run the N peril is not in error, its catfile identical to
            the run without previous year folder, exit code 1 and, at the end of the log, each
            year-on-year error with its reason; a
            previous year folder inside the N input folder is not read as N perils.
        """
        write_peril(self.current / "Aviation")
        write_run_settings(self.current, SMALL_RUN)

        _, result = self.previous_year(self.root / "does_not_exist")
        self.check_equal("missing folder: run", result.run_log.codes("ERROR"), {"YOY-FOLDER"})
        self.check_equal("missing folder: peril", self.codes(result, "Aviation", "ERROR"), {"YOY-FOLDER"})
        self.check_equal("missing folder: no N-1 peril", result.perils, {})

        write_run_settings(self.root / "empty")
        _, result = self.previous_year(self.root / "empty")
        self.check_true("folder without peril", any("no peril folder" in i.message for i in result.run_log.errors))

        write_previous_peril(self.previous / "Aviation", lobs=modified_lobs(Hull={"loss2": 1e3}))  # loss RP2 < loss RP1
        write_run_settings(self.previous)
        _, result = self.previous_year()
        self.check_equal("N-1 peril in error: run", result.run_log.codes("ERROR"), {"YOY-PREVIOUS-INPUTS"})
        self.check_equal("N-1 peril in error: N peril", self.codes(result, "Aviation"), {"YOY-PERIL-MATCH"})

        reference = self.root / "out_reference"
        self.check_equal("exit code without previous year", run(self.current, output_dir=reference, workers=1), 0)
        write_run_settings(self.current, {"previous_year_inputs": "../inputs_2026"})
        output = self.root / "out_yoy"
        with self.assertLogs("multiline", level="INFO") as logs:
            exit_code = run(self.current, output_dir=output, workers=1)
        self.check_equal("exit code with a faulty previous year", exit_code, 1)
        self.check_true("year-on-year summary", any("Year-on-year analysis: 1 problem(s)" in line
                                                    for line in logs.output), "\n".join(logs.output[-5:]))
        self.check_true("reason in the summary", any("[YOY-PREVIOUS-INPUTS]" in line and "loss at RP2 must be greater" in line
                                                     for line in logs.output[-3:]), "\n".join(logs.output[-3:]))
        summary = [line for line in logs.output if line.rstrip().endswith(("OK", "WARNING", "ERROR"))]
        self.check_true("N peril not in error", any("Aviation" in line and not line.rstrip().endswith("ERROR")
                                                    for line in summary), "\n".join(summary))
        catfiles = [sorted((folder / "Aviation" / "catfile").glob("*.csv")) for folder in (reference, output)]
        self.check_true("same N catfile", catfiles[0][0].read_bytes() == catfiles[1][0].read_bytes())
        with open(output / "input_checks.csv", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        self.check_true("N-1 errors listed", any(row["peril"] == "previous year/Aviation" and row["severity"] == "ERROR"
                                                 for row in rows))
        self.check_true("YOY-PREVIOUS-INPUTS listed", any(row["code"] == "YOY-PREVIOUS-INPUTS" for row in rows))

        write_previous_peril(self.current / "previous_year" / "Aviation")   # N-1 folder inside the N folder
        write_run_settings(self.current / "previous_year")
        write_run_settings(self.current, {"previous_year_inputs": "previous_year"})
        output = self.root / "out_nested"
        with self.assertLogs("multiline", level="INFO") as logs:
            exit_code = run(self.current, output_dir=output, workers=1)
        self.check_equal("nested previous year: exit code", exit_code, 0)
        self.check_true("nested previous year: N perils", sorted(p.name for p in output.iterdir() if p.is_dir()
                                                                 and (p / "catfile").is_dir()) == ["Aviation"])
        self.check_true("nested previous year: message", any("inside the input folder" in line for line in logs.output))
        self.check_true("nested previous year: matched", any("previous year peril Aviation" in line
                                                             for line in logs.output))

    def test_peril_matching(self):
        """[YOY-004] Perils matched by entity and peril; unmatched perils reported

        Purpose: the folders may be renamed or reorganised between two years; the peril is the
            entity and the man-made peril, the zone deciding only between several.
        Source: docs/yoy.md section 4 (matching of the perils).
        Expected: matched whatever the folder names and depth; zone used when an entity has two
            perils of the same kind; a new N peril -> YOY-PERIL-MATCH warning, no year-on-year;
            an N-1 peril without N peril -> YOY-PERIL-MATCH warning in the run log; two N-1
            perils for one N peril (same zone) -> YOY-PERIL-MATCH error.
        """
        write_nested_peril(self.current, "France/Aviation")
        write_nested_peril(self.current, "France/Marine_FR", {"peril": "Marine"})
        write_nested_peril(self.current, "France/Marine_BE", {"peril": "Marine", "zone": "Belgium"})
        write_peril(self.current / "Germany_Aviation", parameters={"entity": "AXA Germany"})
        write_run_settings(self.current)
        write_previous_peril(self.previous / "avia")
        write_previous_peril(self.previous / "mar_be", parameters={"peril": "Marine", "zone": "Belgium"})
        write_previous_peril(self.previous / "mar_fr", parameters={"peril": "Marine"})
        write_previous_peril(self.previous / "spain", parameters={"entity": "AXA Spain"})
        write_run_settings(self.previous)

        _, result = self.previous_year()
        self.check_equal("matches", {name: p.name for name, p in result.perils.items()},
                         {"France/Aviation": "avia", "France/Marine_BE": "mar_be", "France/Marine_FR": "mar_fr"})
        self.check_equal("new N peril", self.codes(result, "Germany_Aviation", "WARNING"), {"YOY-PERIL-MATCH"})
        self.check_true("dropped N-1 peril", any("'spain'" in i.message for i in result.run_log.warnings),
                        "; ".join(i.describe() for i in result.run_log.issues))
        self.check_true("no error", not result.has_errors)

        write_previous_peril(self.previous / "avia_copy")
        _, result = self.previous_year()
        self.check_equal("two N-1 perils", self.codes(result, "France/Aviation", "ERROR"), {"YOY-PERIL-MATCH"})
        self.check_true("ambiguous peril not matched", "France/Aviation" not in result.perils)

    def test_renamed_lobs(self):
        """[YOY-005] LoBs matched by name; renamed LoBs through the mapping file

        Purpose: a LoB renamed between two years must go through every step as the same LoB
            (N-1 name until step 8, N name at step 9, docs/yoy.md section 5); a rename not
            declared is flagged (rule: keep the LoB names from one year to the next).
        Source: docs/yoy.md section 4, file LoB_mapping_previous_year.csv (decision of 2026-12-23:
            renames only).
        Expected: without mapping file the N-1 LoBs keep their names (Property leaves at step 1,
            Property_2027 comes at step 9) and the warning YOY-RENAME names both; with the file (French CSV format) Property ->
            Property_2027: the N-1 LoBs carry the N names, with their N-1 scenario, miss factor
            and correlations, the catfile order renamed, no warning; a swap of two names is applied as such.
        """
        lobs_n = renamed_lobs({"Property": "Property_2027"}, modified_lobs(Hull={"loss1": 7e6}))
        corr = {"Hull": {"Hull": 1, "Liability": 0.2, "Property": 0.7},
                "Liability": {"Hull": 0.2, "Liability": 1, "Property": 0.4},
                "Property": {"Hull": 0.7, "Liability": 0.4, "Property": 1}}
        write_peril(self.current / "Aviation", lobs=lobs_n)
        write_run_settings(self.current)
        write_previous_peril(self.previous / "Aviation", correlation=corr, order={"corr": ["Property", "Hull", "Liability"]})
        write_run_settings(self.previous)

        _, result = self.previous_year()
        self.check_equal("without mapping: N-1 LoBs", list(result.perils["Aviation"].peril.lobs),
                         ["Hull", "Liability", "Property"])
        renames = [i for i in result.logs["Aviation"].warnings if i.code == "YOY-RENAME"]
        self.check_true("without mapping: warning YOY-RENAME naming the removed and the added LoB",
                        len(renames) == 1 and "Property" in renames[0].message
                        and "Property_2027" in renames[0].message, str([i.describe() for i in renames]))

        write_csv(self.current / "Aviation" / MAPPING_FILE, ["LoB_previous_year", "LoB"],
                  [["Property", "Property_2027"]], style="French")
        _, result = self.previous_year()
        matched = result.perils["Aviation"]
        peril = matched.peril
        self.check_equal("N-1 LoBs under their N names", list(peril.lobs), ["Hull", "Liability", "Property_2027"])
        self.check_equal("renamed", matched.renamed, {"Property_2027": "Property"})
        self.check_equal("LoB name inside", peril.lobs["Property_2027"].name, "Property_2027")
        self.check_equal("N-1 scenario kept", peril.lobs["Property_2027"].scenario.loss_1, BASE_LOBS["Property"]["loss1"])
        self.check_equal("N-1 miss factor kept", peril.lobs["Property_2027"].miss_factor, BASE_LOBS["Property"]["mf"])
        self.check_equal("N-1 Hull unchanged", peril.lobs["Hull"].scenario.loss_1, BASE_LOBS["Hull"]["loss1"])
        self.check_equal("correlation labels", list(peril.correlation.index), list(peril.lobs))
        self.check_equal("correlation Hull / Property_2027", peril.correlation.loc["Hull", "Property_2027"], 0.7)
        self.check_equal("correlation Liability / Property_2027", peril.correlation.loc["Property_2027", "Liability"],
                         0.4)
        self.check_equal("catfile order renamed", peril.input_order, ["Property_2027", "Hull", "Liability"])
        self.check_equal("issues", [i.describe() for i in result.logs["Aviation"].issues], [])

        write_peril(self.current / "Aviation", lobs=renamed_lobs({"Hull": "Liability", "Liability": "Hull"}))
        write_csv(self.current / "Aviation" / MAPPING_FILE, ["LoB_previous_year", "LoB"],
                  [["Hull", "Liability"], ["Liability", "Hull"]])
        _, result = self.previous_year()
        peril = result.perils["Aviation"].peril
        self.check_equal("swap: N-1 Hull now Liability", peril.lobs["Liability"].scenario.loss_1,
                         BASE_LOBS["Hull"]["loss1"])
        self.check_equal("swap: N-1 Liability now Hull", peril.lobs["Hull"].scenario.loss_1,
                         BASE_LOBS["Liability"]["loss1"])
        self.check_equal("swap: correlation follows", peril.correlation.loc["Hull", "Property"], 0.4)

    def test_mapping_checks(self):
        """[YOY-006] Mapping file checks: unknown LoB, LoB mapped twice (no split or merge), format

        Purpose: a wrong mapping would compare unrelated LoBs; it must be refused with a clear
            message, the peril then having no year-on-year analysis (the N run is unaffected).
        Source: docs/yoy.md section 4 (decision of 2026-12-23: no split or merge).
        Expected: YOY-MAPPING error with the expected message for each case and no N-1 inputs
            for the peril; a LoB mapped to itself is only a warning.
        """
        write_peril(self.current / "Aviation", lobs=renamed_lobs({"Property": "Property_2027"}))
        write_run_settings(self.current)
        write_previous_peril(self.previous / "Aviation", custom=BASE_CUSTOM)
        write_run_settings(self.previous)
        header = ["LoB_previous_year", "LoB"]
        cases = {
            "unknown N-1 LoB": (header, [["Motor", "Property_2027"]], "is not a LoB of the previous year"),
            "unknown N LoB": (header, [["Property", "Motor"]], "is not a LoB of N"),
            "split": (header, [["Property", "Property_2027"], ["Property", "Hull"]], "split is not handled"),
            "merge": (header, [["Property", "Property_2027"], ["Cargo", "Property_2027"]], "merge is not handled"),
            "merge with a kept LoB": (header, [["Cargo", "Hull"]], "also a LoB of the previous year"),
            "missing column": (["Old", "New"], [["Property", "Property_2027"]], "needs the columns"),
            "empty name": (header, [["Property", " "]], "empty LoB name"),
        }
        for case, (columns, rows, message) in cases.items():
            write_csv(self.current / "Aviation" / MAPPING_FILE, columns, rows)
            _, result = self.previous_year()
            errors = [i for i in result.logs["Aviation"].errors if i.code == "YOY-MAPPING"]
            self.check_true(f"{case}: YOY-MAPPING error", any(message in i.message for i in errors),
                            "; ".join(i.describe() for i in result.logs["Aviation"].issues))
            self.check_true(f"{case}: no year-on-year", "Aviation" not in result.perils)

        write_csv(self.current / "Aviation" / MAPPING_FILE, header, [["Property", "Property_2027"], ["Hull", "Hull"]])
        _, result = self.previous_year()
        self.check_equal("self mapping: warning only", self.codes(result, "Aviation", "WARNING"), {"YOY-MAPPING"})
        self.check_true("self mapping: peril matched", "Aviation" in result.perils)

    def test_amount_unit(self):
        """[YOY-007] N-1 amounts converted to the unit of N

        Purpose: an entity changing its amount unit between two years must not show a factor
            1,000 as a year-on-year effect.
        Source: docs/yoy.md section 4 (amount unit); units Units / Thousands / Millions.
        Expected: N-1 in Thousands, N in Units: every amount x 1,000 (threshold, losses, PML,
            custom table), miss factors, frequency and correlations unchanged; N-1 in Millions,
            N in Thousands: x 1,000; same unit: the N-1 inputs unchanged.
        """
        thousand = {"Hull": {**BASE_LOBS["Hull"], **{k: BASE_LOBS["Hull"][k] / 1e3
                                                      for k in ("threshold", "loss1", "loss2", "pml")}}}
        custom_k = {"Cargo": {"losses": BASE_CUSTOM["Cargo"]["losses"] / 1e3, "mf": 0.1}}
        write_peril(self.current / "Aviation", lobs={"Hull": BASE_LOBS["Hull"]}, custom=BASE_CUSTOM)
        write_run_settings(self.current)
        write_previous_peril(self.previous / "Aviation", lobs=thousand, custom=custom_k, parameters={"amount_unit": "Thousands"})
        write_run_settings(self.previous)

        perils, result = self.previous_year()
        matched = result.perils["Aviation"]
        current = perils["Aviation"][0]
        self.check_equal("unit factor", matched.unit_factor, 1e3)
        for field in ("threshold", "loss_1", "loss_2", "pml", "return_period_1", "return_period_2"):
            self.check_close(f"Hull {field}", getattr(matched.peril.lobs["Hull"].scenario, field),
                             getattr(current.lobs["Hull"].scenario, field), rel_tol=1e-12)
        self.check_true("custom losses", np.allclose(matched.peril.lobs["Cargo"].custom_losses,
                                                     current.lobs["Cargo"].custom_losses, rtol=1e-12))
        self.check_equal("miss factors", {n: lob.miss_factor for n, lob in matched.peril.lobs.items()},
                         {n: lob.miss_factor for n, lob in current.lobs.items()})
        self.check_equal("frequency", matched.peril.parameters.frequency_mean, current.parameters.frequency_mean)
        self.check_true("correlation", matched.peril.correlation.equals(current.correlation))

        write_peril(self.current / "Aviation", lobs={"Hull": BASE_LOBS["Hull"]}, custom=BASE_CUSTOM,
                    parameters={"amount_unit": "Thousands"})
        write_previous_peril(self.previous / "Aviation", lobs=thousand, custom=custom_k, parameters={"amount_unit": "Millions"})
        _, result = self.previous_year()
        self.check_equal("Millions -> Thousands", result.perils["Aviation"].unit_factor, 1e3)

        write_previous_peril(self.previous / "Aviation", lobs=thousand, custom=custom_k, parameters={"amount_unit": "Thousands"})
        _, result = self.previous_year()
        _, previous = load_folder(self.previous)
        self.check_true("same unit: unchanged", peril_signature(result.perils["Aviation"].peril)
                        == peril_signature(previous["Aviation"][0]))

    def test_currency(self):
        """[YOY-008] Different currency: no year-on-year for the peril, error YOY-CURRENCY

        Purpose: the model has no exchange rate; comparing amounts in two currencies would show
            the exchange rate as an effect.
        Source: docs/yoy.md section 4 (currency).
        Expected: N-1 in USD and N in EUR -> YOY-CURRENCY error, no N-1 inputs for the peril;
            the other peril (same currency) still matched; the N inputs untouched.
        """
        write_peril(self.current / "Aviation")
        write_peril(self.current / "Marine", parameters={"peril": "Marine"})
        write_run_settings(self.current)
        write_previous_peril(self.previous / "Aviation", parameters={"currency": "USD - US Dollar"})
        write_previous_peril(self.previous / "Marine", parameters={"peril": "Marine"})
        write_run_settings(self.previous)

        perils, result = self.previous_year()
        self.check_equal("YOY-CURRENCY", self.codes(result, "Aviation", "ERROR"), {"YOY-CURRENCY"})
        self.check_equal("perils with year-on-year", list(result.perils), ["Marine"])
        self.check_equal("N peril log untouched", perils["Aviation"][1].codes(), set())


if __name__ == "__main__":
    unittest.main()
