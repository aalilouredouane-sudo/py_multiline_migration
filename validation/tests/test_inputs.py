"""Reading of the input folder: formats, LoB keying, legacy compatibility, run settings."""

import re
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np
import openpyxl

from multiline.common.issues import IssueLog
from multiline.common.model import SIMULATION_SEED, SeverityLaw, parse_severity_law
from multiline.common.referential import (CURRENCIES, ENTITIES, PERILS, REFERENTIAL, ZONES, canonical_name, code_of,
                                          resolve_code)
from multiline.inputs.legacy import LEGACY_USER_CHOICE, convert_legacy_inputs, read_legacy_user_choice
from multiline.inputs.parameters import (PERIL_PARAMETER_SPECS, PERILS_FIRST_ROW, PERILS_KEY_ROW,
                                         read_parameters_workbook)
from multiline.inputs.reading import find_peril_dirs, load_peril, read_run_settings
from tests.builders import BASE_CUSTOM, BASE_LOBS, BASE_PARAMETERS, update_parameters_workbook, write_peril, write_run_settings
from tests.evidence import TraceableTestCase

INPUTS_DIR = Path(__file__).resolve().parent / "data" / "inputs"

# Copied verbatim from the R tool, PS6_multiline_main_eframe_Local.R line 91.
R_ENTITY_SWITCH = (
    '"AXA Corporate Solutions"="ACS","Avanssur"="AGD","AXA Yuzzu"="Yuzzu","AXA Direct Japan"="DJP",'
    '"AXA Direct Korea"="DRK","AXA Direct Seguros"="DSG","QUIXA"="QXA","AXA Alegria"="DZA","AXA Art"="ART",'
    '"AXA Belgium"="BEL","AXA Switzerland"="CHE","AXA Tian Peng"="CHN","AXA Colombia"="COL",'
    '"AXA Czech Republic"="CZE","AXA Germany"="DEU","AXA Spain"="ESP","AXA Global Reinsurance"="AGR",'
    '"AXA France"="FRA","AXA UK"="GBR","AXA Gulf"="GLF","AXA Greece"="GRC","AXA Hong Kong"="HKG",'
    '"AXA India"="IDN","AXA Indonesia"="IND","AXA Ireland"="IRL","AXA Italy"="ITA","AXA Lebanon"="LBN",'
    '"AXA Luxembourg"="LUX","AXA Morocco"="MAR","AXA Mexico"="MEX","AXA MPS"="MPS","AXA Malaysia"="MYS",'
    '"AXA Nigeria"="NGA","AXA Phillipines"="PHL","AXA Poland"="POL","AXA Singapore"="SGP","AXA Thailand"="THA",'
    '"AXA Turkey"="TUR","AXA XL"="XLC"'
)
# Migration decision of 2026-12-20: entities kept and their codes.
KEPT_ENTITIES = {
    "AXA Direct Japan": "ADJ", "AXA Direct Korea": "ADK", "AXA Belgium": "BEL", "AXA Switzerland": "CHE",
    "AXA Germany": "DEU", "AXA Spain": "ESP", "AXA France": "FRA", "AXA UK": "GBR", "AXA Ireland": "IRL",
    "AXA Italy": "ITA", "AXA Mexico": "MEX", "AXA XL": "XL",
}


def peril_signature(peril):
    """Comparable content of a PerilInputs (everything but the folder and the input format)."""
    lobs = {}
    for name, lob in peril.lobs.items():
        lobs[name] = (
            lob.miss_factor,
            lob.severity_law,
            lob.scenario,
            None if lob.custom_losses is None else tuple(lob.custom_losses),
            None if lob.custom_percentiles is None else tuple(lob.custom_percentiles),
        )
    return {
        "parameters": peril.parameters,
        "lob_order": list(peril.lobs),
        "lobs": lobs,
        "correlation_labels": (list(peril.correlation.index), list(peril.correlation.columns)),
        "correlation": peril.correlation.to_numpy().tolist(),
    }


class InputsTest(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def load(self, folder):
        peril, log = load_peril(folder)
        self.check_equal(f"{Path(folder).name}: input errors", [i.describe() for i in log.errors], [])
        return peril

    def test_same_inputs_whatever_the_csv_format(self):
        """[INP-010] The same peril written in every CSV format gives identical inputs

        Purpose: the automatic detection must make the CSV format irrelevant to the results.
        Source: R input formats English / French / German + tab-separated Excel export.
        Expected: identical PerilInputs (parameters, LoBs, scenarios, custom table,
            correlation) for the 4 formats, scenario and custom LoBs included.
        """
        signatures = {}
        for style in ("English", "French", "German", "Tab"):
            folder = write_peril(self.folder / style, style=style, custom=BASE_CUSTOM)
            signatures[style] = peril_signature(self.load(folder))
        for style in ("French", "German", "Tab"):
            self.check_true(f"{style} == English", signatures[style] == signatures["English"])

    def test_lob_order_does_not_matter(self):
        """[BUG-001] Severities stay attached to their LoB whatever the order of the files

        Purpose: non-regression of the R bug "Cas A": R matched Distributions_LoB.csv to the
            correlation matrix by row position, so a different LoB order silently swapped the
            severity laws (STEC -29% observed on the multi_lob test case).
        Source: R run of 2026-12-20 on multi_lob with the correlation matrix reversed
            (Engineering_CAR RP250 35 -> 5.0 simulated); R code 1-datatreatment.R reorders the
            files by the correlation matrix but 2-fit_scenarios.R reads distrib_Lob[j, ].
        Expected: with every file in a different LoB order, the inputs are identical to the
            reference ones, LoBs are sorted by name and each LoB keeps its own law and scenario.
        """
        reference = peril_signature(self.load(write_peril(self.folder / "reference")))
        names = list(BASE_LOBS)
        shuffled = write_peril(
            self.folder / "shuffled",
            order={
                "miss": names[::-1],
                "corr": [names[1], names[2], names[0]],
                "scenarios": [names[2], names[0], names[1]],
                "laws": names[::-1],
            },
        )
        peril = self.load(shuffled)
        self.check_true("inputs identical to the reference", peril_signature(peril) == reference)
        self.check_equal("LoBs sorted by name", list(peril.lobs), sorted(names))
        for name in names:
            self.check_equal(f"{name}: law", peril.lobs[name].severity_law, parse_severity_law(BASE_LOBS[name]["law"]))
            self.check_equal(f"{name}: RP2 loss", peril.lobs[name].scenario.loss_2, BASE_LOBS[name]["loss2"])

    def test_conversion_keeps_every_value(self):
        """[INP-012] The conversion of an R input folder keeps every value

        Purpose: the tool reads the current format only; the last R input folder is converted
            once (transition year) and the conversion must not change any value.
        Source: generated test cases tests/data/inputs (R format) converted with
            multiline.inputs.legacy.convert_legacy_inputs; R user_choice variables.
        Expected: every peril of the 3 test cases reads without error once converted; each peril
            parameter equals its user_choice value (names in their current spelling); the CSV
            files are copied byte for byte.
        """
        for case in ("multi_peril", "multi_lob", "mixed"):
            converted = self.folder / case
            convert_legacy_inputs(INPUTS_DIR / case, converted)
            for peril_dir in find_peril_dirs(INPUTS_DIR / case):
                where = f"{case}/{peril_dir.name}"
                legacy = read_legacy_user_choice(peril_dir / LEGACY_USER_CHOICE)
                current = self.load(converted / peril_dir.name)
                for spec in PERIL_PARAMETER_SPECS:
                    if not spec.legacy_name or spec.legacy_name not in legacy:
                        continue
                    value = legacy[spec.legacy_name]
                    expected = canonical_name(spec.key, value) if spec.key in REFERENTIAL else float(value)
                    actual = getattr(current.parameters, spec.key)
                    self.check_equal(f"{where}: {spec.key}", actual if spec.key in REFERENTIAL else float(actual),
                                     expected)
                for csv_file in sorted(peril_dir.glob("*.csv")):
                    self.check_true(f"{where}: {csv_file.name} copied unchanged",
                                    csv_file.read_bytes() == (converted / peril_dir.name / csv_file.name).read_bytes())

    def test_severity_law_spellings(self):
        """[INP-013] Severity law names are accepted in their usual spellings

        Purpose: Distributions_LoB.csv written by hand or by the R Decision Helper must be read.
        Source: R names (2-fit_scenarios.R: "Lognormale", "Weibull", "Pareto Right Truncated",
            "Generalized Pareto") and usual English variants.
        Expected: each spelling maps to its law, case and extra spaces ignored; unknown names
            give None.
        """
        expected = {
            "Lognormale": SeverityLaw.LOGNORMAL, "lognormal": SeverityLaw.LOGNORMAL, " LNORM ": SeverityLaw.LOGNORMAL,
            "Weibull": SeverityLaw.WEIBULL, "Generalized Pareto": SeverityLaw.GPD, "GPD": SeverityLaw.GPD,
            "generalised  pareto": SeverityLaw.GPD, "Pareto Right Truncated": SeverityLaw.PARETO_RT,
            "Gamma": None, "": None,
        }
        for text, law in expected.items():
            self.check_equal(f"law of {text!r}", parse_severity_law(text), law)

    def test_entity_list_follows_the_migration_decision(self):
        """[INP-014] Entities and codes follow the migration decision

        Purpose: only the entities kept for the migration are offered; their codes build the
            ReMetrica catfile name and must stay those of the R tool unless decided otherwise.
        Source: R switch of PS6_multiline_main_eframe_Local.R line 91 (copied in this test);
            user decision of 2026-12-20 (12 entities kept; AXA Direct Japan DJP -> ADJ,
            AXA Direct Korea DRK -> ADK, AXA XL XLC -> XL).
        Expected: exactly the 12 kept entities with the decided codes; every kept entity exists
            in the R list; codes differ from R only for the 3 decided changes; an entity outside
            the suggestions (AXA India) is not in the list and keeps its own name as code.
        """
        r_codes = dict(re.findall(r'"([^"]+)"="([^"]+)"', R_ENTITY_SWITCH))
        self.check_equal("entities and codes", ENTITIES, KEPT_ENTITIES)
        self.check_equal("kept entities missing from R", sorted(set(ENTITIES) - set(r_codes)), [])
        changes = {name: (r_codes[name], code) for name, code in ENTITIES.items() if r_codes[name] != code}
        self.check_equal("code changes vs R (R, Python)", changes,
                         {"AXA Direct Japan": ("DJP", "ADJ"), "AXA Direct Korea": ("DRK", "ADK"), "AXA XL": ("XLC", "XL")})
        self.check_equal("AXA India not in the list", code_of("entity", "AXA India"), None)
        self.check_equal("AXA India free code", resolve_code("entity", "AXA India"), "AXAIndia")

    def test_peril_zone_currency_lists_follow_the_migration_decision(self):
        """[INP-023] Perils, zones and currencies follow the migration decision

        Purpose: the drop-down lists offer exactly the values decided for the migration; the
            codes build the ReMetrica catfile name.
        Source: user decision of 2026-12-20: 19 perils with their codes; zones = countries of
            the 12 kept entities + WORLDWIDE + United States (AXA XL); currencies = currencies
            of the kept entities + USD (AXA XL).
        Expected: the three lists and codes exactly as decided; every code unique within its
            list.
        """
        expected_perils = {
            "Marine": "MA", "Aviation": "AV", "Conflagration": "CF", "Conflagration Hazardous": "CFHZ",
            "Conflagration Urban": "CFUB", "Conflagration Non Hazardous": "CFNH", "Conflagration OPG": "CFOP",
            "Construction": "CO", "Health": "HE", "Nuclear": "NU", "Liability": "LB", "Cyber": "CB",
            "Terrorism": "TE", "Political Crisis and War": "PW", "Political Crisis and War Riot": "PWRI",
            "Political Crisis and War Aviation Terrorism": "PWAT", "Political Crisis and War War": "PWWA",
            "Political Crisis and War Sectoral Crisis": "PWSC", "Other": "OTH",
        }
        expected_zones = {
            "WORLDWIDE": "WLD", "Belgium": "BEL", "France": "FRA", "Germany": "DEU", "Ireland": "IRL", "Italy": "ITA",
            "Japan": "JPN", "Korea (South)": "KOR", "Mexico": "MEX", "Spain": "ESP", "Switzerland": "CHE",
            "United Kingdom": "GBR", "United States": "USA",
        }
        expected_currencies = {"CHF", "EUR", "GBP", "JPY", "KRW", "MXN", "USD"}
        self.check_equal("perils and codes", PERILS, expected_perils)
        self.check_equal("zones and codes", ZONES, expected_zones)
        self.check_equal("currency codes", set(CURRENCIES.values()), expected_currencies)
        for parameter, names in REFERENTIAL.items():
            codes = list(names.values())
            self.check_equal(f"{parameter}: duplicated codes", sorted({c for c in codes if codes.count(c) > 1}), [])

    def test_legacy_spellings_are_accepted(self):
        """[INP-015] Legacy spellings and ISO codes are accepted in the parameter values

        Purpose: legacy user_choice files use the R spellings (with typos); users may also type
            a currency ISO code.
        Source: R lists of PS6_multiline_main_eframe_Local.R lines 91-96 (legacy spellings);
            multiline/common/referential.py.
        Expected: "Euro Member Countries", "EUR" and "eur" -> EUR; "Health-PA-WC" -> HE;
            "Terror" -> TE;
            "United Kingdom Pound" -> GBP; "  axa   uk " -> AXA UK; unknown values -> None.
        """
        cases = [
            ("currency", "Euro Member Countries", "EUR"), ("currency", "EUR", "EUR"), ("currency", "eur", "EUR"),
            ("currency", "United Kingdom Pound", "GBP"), ("peril", "Health-PA-WC", "HE"), ("peril", "Terror", "TE"),
            ("entity", "  axa   uk ", "GBR"), ("entity", "AXA Mars", None), ("peril", "Volcano", None),
        ]
        for parameter, value, code in cases:
            self.check_equal(f"{parameter} {value!r}", code_of(parameter, value), code)
        self.check_equal("canonical name", canonical_name("entity", "  axa   uk "), "AXA UK")
        for parameter, names in REFERENTIAL.items():
            self.check_true(f"{parameter}: codes defined", all(code for code in names.values()))

    def test_run_settings(self):
        """[INP-016] Run settings are read from the Run sheet of parameters.xlsx, which is required

        Purpose: entities set the run options in the input folder, never in the code; the seed
            is fixed and cannot be changed by the user.
        Source: migration decisions of 2026-12-20 (no parameter in main.py; fixed seed not
            editable; outputs always comma / dot); multiline/inputs/parameters.py specs.
        Expected: without parameters.xlsx, no settings and a CHK-RUN-SETTINGS error (the run
            cannot start); with the file, the values of its Run sheet, the output folder and the previous year
            folder resolved relative to the input folder, without warning; no seed and no CSV format in
            the settings, a "seed" row added by hand is ignored, the seed stays SIMULATION_SEED.
        """
        log = IssueLog()
        self.check_equal("no parameters.xlsx: no settings", read_run_settings(self.folder, log), None)
        self.check_equal("no parameters.xlsx: error", log.codes("ERROR"), {"CHK-RUN-SETTINGS"})

        write_run_settings(self.folder, {"run_name": "test", "output_folder": "../results", "simulated_years": 200_000,
                                         "catfile_years": 10_000, "plots": "No",
                                         "previous_year_inputs": "../inputs_2026"})
        workbook = openpyxl.load_workbook(self.folder / "parameters.xlsx")
        workbook["Run"].append(["seed", "ADVANCED", "Random seed", 7])  # user trying to add a seed
        workbook.save(self.folder / "parameters.xlsx")
        log = IssueLog()
        settings = read_run_settings(self.folder, log)
        self.check_equal("run name", settings.run_name, "test")
        self.check_equal("output folder", settings.output_dir, (self.folder / "../results").resolve())
        self.check_equal("simulated / catfile years", (settings.simulated_years, settings.catfile_years),
                         (200_000, 10_000))
        self.check_equal("plots", settings.plots, False)
        self.check_equal("source", settings.source, "parameters.xlsx")
        self.check_equal("no error", log.errors, [])
        self.check_equal("previous year folder", settings.previous_year_inputs, (self.folder / "../inputs_2026").resolve())
        self.check_equal("no warning", log.warnings, [])
        self.check_true("no seed setting", not hasattr(settings, "seed"))
        self.check_true("no CSV format setting", not hasattr(settings, "csv_format"))
        self.check_equal("fixed seed", SIMULATION_SEED, 20240101)

    def test_workbook_read_by_key(self):
        """[INP-017] parameters.xlsx is read by key, not by row or column position

        Purpose: users may move rows or columns and rename labels without breaking the reading.
        Source: multiline/inputs/parameters.py (keys in the hidden column A of the Run sheet and in the
            hidden row of the Perils sheet).
        Expected: after moving the Run rows, swapping the frequency mean / variance columns of
            the Perils sheet and renaming every label, the values read are unchanged.
        """
        write_peril(self.folder / "peril", parameters={"frequency_mean": 0.1, "frequency_variance": 0.2})
        path = self.folder / "parameters.xlsx"
        before = read_parameters_workbook(path)
        workbook = openpyxl.load_workbook(path)
        run = workbook["Run"]
        rows = [[cell.value for cell in row] for row in run.iter_rows(min_row=6, max_row=12, max_col=4)]
        rows = rows[2:4] + rows[:2] + rows[4:]  # simulation rows first
        for offset, values in enumerate(rows):
            for column, value in enumerate(values, start=1):
                run.cell(row=6 + offset, column=column).value = value  # cell(value=None) would not clear
            run.cell(row=6 + offset, column=3).value = f"renamed label {offset}"
        perils = workbook["Perils"]
        keys = {cell.value: cell.column for cell in perils[PERILS_KEY_ROW]}
        mean, variance = keys["frequency_mean"], keys["frequency_variance"]
        for row in (PERILS_KEY_ROW, PERILS_FIRST_ROW):
            a, b = perils.cell(row, mean), perils.cell(row, variance)
            a.value, b.value = b.value, a.value
        for cell in perils[PERILS_KEY_ROW + 1]:
            cell.value = f"renamed {cell.column}"
        workbook.save(path)
        after = read_parameters_workbook(path)
        self.check_equal("values unchanged", after, before)

    def test_peril_folder_matching(self):
        """[INP-024] Perils sheet rows are matched to the folders whatever the path spelling

        Purpose: entities type folder paths by hand (Windows backslashes, other case, ./
            prefix, nested folders); the row of the Perils sheet must still be found, and a
            user_choice file of the R tool left in the folder is ignored.
        Source: migration decision of 2026-12-21 (single parameters.xlsx); multiline/inputs/reading.py
            (folder_key).
        Expected: "./Aviation", "ENTITY1\\marine\\" and "entity1/Hull Cover" match the
            folders Aviation, Entity1/Marine and Entity1/Hull Cover: the three perils load with
            the target years of their rows (2028, 2029, 2030), although Entity1/Marine also
            holds an R user_choice file with target year 2027.
        """
        inputs = self.folder / "inputs"
        write_peril(inputs / "Aviation", listed=False)
        write_peril(inputs / "Entity1" / "Marine", legacy=True, parameters={"peril": "Marine"})
        write_peril(inputs / "Entity1" / "Hull Cover", listed=False, parameters={"peril": "Construction"})
        rows = {"./Aviation": ("Aviation", 2028), "ENTITY1\\marine\\": ("Marine", 2029),
                "entity1/Hull Cover": ("Construction", 2030)}
        for folder, (peril_name, year) in rows.items():
            update_parameters_workbook(inputs, peril_row={"folder": folder, **BASE_PARAMETERS, "peril": peril_name,
                                                          "target_year": year})
        expected = {"Aviation": 2028, "Entity1/Marine": 2029, "Entity1/Hull Cover": 2030}
        found = {peril_dir.relative_to(inputs).as_posix(): peril_dir for peril_dir in find_peril_dirs(inputs)}
        self.check_equal("folders found", sorted(found), sorted(expected))
        for name, year in expected.items():
            peril, log = load_peril(found[name], inputs)
            self.check_true(f"{name}: loaded", peril is not None, [i.describe() for i in log.errors])
            self.check_equal(f"{name}: target year of its row", peril.parameters.target_year, year)

    def test_parameter_value_conversions(self):
        """[INP-019] Parameter values typed as text are converted, invalid ones reported

        Purpose: values typed in Excel as text ("0,1", "1 000 000") must be understood;
            impossible values must be reported with the parameter name.
        Source: convert_parameter in multiline/inputs/reading.py.
        Expected: "0,1" -> 0.1, "1 000 000" -> 1000000, 2027.0 -> 2027; 2027.5, "abc" and -1
            give CHK-PARAM-VALUE errors naming the parameter.
        """
        folder = write_peril(self.folder / "text", parameters={"frequency_mean": "0,1", "frequency_variance": "0,1",
                                                               "last_event_id": "1 000 000", "target_year": 2027.0})
        peril = self.load(folder)
        self.check_equal("frequency mean", peril.parameters.frequency_mean, 0.1)
        self.check_equal("last event ID", peril.parameters.last_event_id, 1_000_000)
        self.check_equal("target year", peril.parameters.target_year, 2027)

        folder = write_peril(self.folder / "bad", parameters={"target_year": 2027.5, "frequency_mean": "abc",
                                                              "frequency_variance": -1})
        _, log = load_peril(folder)
        messages = [issue.location for issue in log.errors if issue.code == "CHK-PARAM-VALUE"]
        self.check_equal("parameters reported", sorted(messages),
                         ["parameter 'Annual mean'", "parameter 'Annual variance'", "parameter 'Target year'"])

    def test_custom_lobs_are_read(self):
        """[INP-018] Custom severity tables are read per LoB

        Purpose: custom LoBs (percentile table) must be read and keyed by name like the
            scenario LoBs.
        Source: R input Multiline_loss_custom.csv (Percentile column + one column per LoB).
        Expected: the custom LoB has law Custom, its percentiles 0..1 and losses as written,
            threshold = first loss and PML = last loss.
        """
        peril = self.load(write_peril(self.folder / "custom", custom=BASE_CUSTOM))
        cargo = peril.lobs["Cargo"]
        self.check_equal("law", cargo.severity_law, SeverityLaw.CUSTOM)
        self.check_true("losses", np.allclose(cargo.custom_losses, BASE_CUSTOM["Cargo"]["losses"]))
        self.check_equal("first / last percentile", (cargo.custom_percentiles[0], cargo.custom_percentiles[-1]),
                         (0.0, 1.0))
        self.check_equal("threshold / PML", (cargo.threshold, cargo.pml), (2e5, 5e7))
        self.check_equal("LoBs sorted by name", list(peril.lobs), ["Cargo", "Hull", "Liability", "Property"])


class ConversionTest(TraceableTestCase):
    def test_conversion_tool(self):
        """[INP-020] The conversion tool writes the current format without touching the legacy folder

        Purpose: entities can migrate their R inputs in one command.
        Source: tool/convert_r_inputs.py (multiline.legacy.convert_legacy_inputs).
        Expected: one parameters.xlsx at the root with one Perils row per peril folder; legacy
            spellings converted (United Kingdom Pound -> GBP - Pound Sterling); legacy run
            settings kept (simulated and catfile years); no user_choice folder in the copy;
            the converted folder loads without error; the legacy folder unchanged; a
            non-empty target refused.
        """
        with tempfile.TemporaryDirectory() as tmp:
            legacy = Path(tmp) / "legacy"
            shutil.copytree(INPUTS_DIR / "mixed", legacy)
            before = sorted(p.relative_to(legacy).as_posix() for p in legacy.rglob("*"))
            target = Path(tmp) / "current"
            report = convert_legacy_inputs(legacy, target)
            self.check_equal("parameter workbooks written", sorted(p.relative_to(target).as_posix()
                                                                  for p in target.rglob("*.xlsx")), ["parameters.xlsx"])
            run_values, perils = read_parameters_workbook(target / "parameters.xlsx")
            rows = {values["folder"]: values for _, values in perils}
            self.check_equal("one row per peril", sorted(rows), ["Aviation", "Construction", "Health-PA-WC", "Marine"])
            self.check_equal("no user_choice folder", list(target.rglob("user_choice")), [])
            self.check_equal("currency converted", rows["Marine"]["currency"], "GBP - Pound Sterling")
            self.check_equal("legacy folder unchanged", sorted(p.relative_to(legacy).as_posix() for p in legacy.rglob("*")),
                             before)
            self.check_equal("simulated years from the legacy file", run_values["simulated_years"], 1_000_000)
            for peril_dir in find_peril_dirs(target):
                peril, log = load_peril(peril_dir, target)
                self.check_true(f"{peril_dir.name}: loads without error", peril is not None,
                                [i.describe() for i in log.errors])
            self.check_true("report lines", len(report) == 5, report)
            with self.assertRaises(Exception):
                convert_legacy_inputs(legacy, target)
            self.check_true("non-empty target refused", True)


if __name__ == "__main__":
    unittest.main()
