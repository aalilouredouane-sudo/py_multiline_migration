"""Input checks: every check is triggered by exactly one modification of a valid peril."""

import math
import tempfile
import unittest
from pathlib import Path

from multiline.common.issues import IssueLog
from multiline.common.model import RunSettings
from multiline.inputs.checks import check_run_inputs
from multiline.inputs.parameters import PERILS_FIRST_ROW, build_parameters_workbook
from multiline.inputs.reading import find_peril_dirs, load_folder, load_peril, read_run_settings
from converted_inputs import converted_test_cases
from tests.builders import (
    BASE_CUSTOM, BASE_LOBS, BASE_PARAMETERS, default_correlation, modified_lobs, write_peril, write_run_settings,
)
from tests.evidence import TraceableTestCase

INPUTS_DIR = converted_test_cases()
WORKERS_COMP = {"law": "Weibull", "threshold": 2e5, "rp1": 50, "loss1": 1e6, "rp2": 200, "loss2": 5e6,
                "pml": 3e7, "mf": 0.5}


class ChecksTest(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self._tmp.name)
        self.count = 0

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def issues(self, **kwargs):
        """Write a peril with the given modifications and return (PerilInputs or None, IssueLog)."""
        self.count += 1
        folder = write_peril(self.folder / f"peril{self.count}", **kwargs)
        return load_peril(folder)

    def expect(self, log, code, severity="ERROR", text=None, location=None):
        matches = [i for i in log.issues if i.code == code and i.severity == severity]
        if text is not None:
            matches = [i for i in matches if text in i.message]
        if location is not None:
            matches = [i for i in matches if i.location == location]
        detail = "; ".join(i.describe() for i in log.issues) or "no issue"
        self.check_true(f"{severity} {code}" + (f" containing {text!r}" if text else "")
                        + (f" at {location!r}" if location else ""), matches, detail)
        return matches

    # ------------------------------------------------------------------ baseline

    def test_valid_inputs_have_no_issue(self):
        """[CHK-001] Valid inputs raise no issue (no false positive)

        Purpose: checks must not bother users with valid inputs; every test case used for the
            R comparison must pass the checks.
        Source: tests/builders.py base peril; generated test cases tests/data/inputs.
        Expected: no issue on the base peril (with and without custom LoB); no error on any
            peril of the 3 test cases (warnings allowed).
        """
        for custom in (None, BASE_CUSTOM):
            peril, log = self.issues(custom=custom)
            self.check_equal(f"base peril (custom={bool(custom)}): issues", [i.describe() for i in log.issues], [])
        for case in ("multi_peril", "multi_lob", "mixed"):
            for peril_dir in find_peril_dirs(INPUTS_DIR / case):
                peril, log = load_peril(peril_dir)
                self.check_equal(f"{case}/{peril_dir.name}: errors", [i.describe() for i in log.errors], [])

    def test_every_problem_is_reported_at_once(self):
        """[CHK-002] All problems of a peril are reported in one run

        Purpose: users must not fix their files one error at a time.
        Source: migration requirement (controls that avoid useless crashes); IssueLog design.
        Expected: a peril with 5 problems in 4 different files gets the 5 check codes in a single
            load, and no PerilInputs is built.
        """
        lobs = modified_lobs(Hull={"loss2": 1e6}, Property={"law": "Gamma"})
        lobs["Liability"] = {**lobs["Liability"], "mf": 1.2}
        corr = default_correlation(sorted(lobs))
        corr["Hull"]["Liability"] = 0.9
        peril, log = self.issues(lobs=lobs, correlation=corr, parameters={"peril": "Volcano"})
        self.check_equal("no peril built", peril, None)
        codes = log.codes("ERROR")
        for code in ("CHK-PARAM-VALUE", "CHK-SCENARIO-VALUES", "CHK-LAW", "CHK-MISS-FACTOR", "CHK-CORR-SYMMETRY"):
            self.check_true(f"{code} reported", code in codes, sorted(codes))

    # ------------------------------------------------------------------ files

    def test_missing_files(self):
        """[CHK-003] Missing input files are reported

        Purpose: a missing file must give a clear message naming the file.
        Source: R required files (1-datatreatment.R list.files_scenario); multiline/inputs/reading.py.
        Expected: CHK-FILE-MISSING for a missing miss-factor file, for a scenario file without
            Distributions_LoB.csv, and when no severity file is given; CHK-PERIL-NOT-LISTED
            (naming the folder) for a peril folder not listed in the Perils sheet of
            parameters.xlsx.
        """
        _, log = self.issues(omit={"Multiline_miss_factors.csv"})
        self.expect(log, "CHK-FILE-MISSING")
        self.check_true("file named", any(i.file == "Multiline_miss_factors.csv" for i in log.errors))
        _, log = self.issues(listed=False)
        self.expect(log, "CHK-PERIL-NOT-LISTED", text=f"'peril{self.count}'")
        _, log = self.issues(omit={"Distributions_LoB.csv"})
        self.expect(log, "CHK-FILE-MISSING")
        self.check_true("file named", any(i.file == "Distributions_LoB.csv" for i in log.errors))
        _, log = self.issues(omit={"Multiline_loss_scenarios.csv", "Distributions_LoB.csv"})
        self.expect(log, "CHK-FILE-MISSING", text="no severity input")

    def test_missing_columns(self):
        """[CHK-004] Missing columns are reported with the expected header

        Purpose: a renamed or deleted column must be reported, not read as garbage.
        Source: R column names (LoBName, Threshold, RP1, Loss_RP1, RP2, Loss_RP2, Limit).
        Expected: CHK-COLUMNS naming the missing column and listing the expected ones.
        """
        text = "LoBName,Threshold,RP1,Loss_RP1,RP2,Loss_RP2\nHull,1,2,3,4,5\n"
        _, log = self.issues(raw_files={"Multiline_loss_scenarios.csv": text})
        issue = self.expect(log, "CHK-COLUMNS", text="pml")[0]
        self.check_true("hint lists the expected columns", "lobname" in issue.hint and "limit" in issue.hint, issue.hint)

    def test_invalid_numbers_are_located(self):
        """[CHK-005] Invalid numbers are reported with their line and column

        Purpose: users must find the faulty cell immediately.
        Source: multiline/inputs/reading.py (_number).
        Expected: CHK-NUMBER at "line 3 (Liability), column loss_1" for a text in a loss cell,
            and the LoB still counted (no spurious CHK-LOB-SETS error).
        """
        text = ("LoBName,Threshold,RP1,Loss_RP1,RP2,Loss_RP2,Limit\nHull,1e6,20,5e6,200,4e7,2e8\n"
                "Liability,5e5,25,three million,250,2.5e7,1e8\nProperty,1e6,30,4e6,200,2e7,1e8\n")
        _, log = self.issues(raw_files={"Multiline_loss_scenarios.csv": text})
        self.expect(log, "CHK-NUMBER", location="line 3 (Liability), column loss_1")
        self.check_true("no spurious LoB-set error", "CHK-LOB-SETS" not in log.codes(), sorted(log.codes()))

    def test_duplicate_lobs(self):
        """[CHK-006] Duplicated LoB names are reported

        Purpose: a LoB listed twice would make the inputs ambiguous.
        Source: multiline/inputs/reading.py (_rows_by_lob, correlation labels).
        Expected: CHK-DUPLICATE-LOB for a LoB repeated in the miss-factor file (with its line)
            and for a repeated correlation row label.
        """
        text = "LoBName,MissFactor\nHull,0\nLiability,0.25\nProperty,0.5\nHull,0\n"
        _, log = self.issues(raw_files={"Multiline_miss_factors.csv": text})
        self.expect(log, "CHK-DUPLICATE-LOB", location="line 5")
        corr = ",Hull,Liability,Property\nHull,1,0.5,0.5\nHull,0.5,1,0.5\nProperty,0.5,0.5,1\n"
        _, log = self.issues(raw_files={"Multiline_severity_correlation_matrix.csv": corr})
        self.expect(log, "CHK-DUPLICATE-LOB")

    # ------------------------------------------------------------------ LoB coherence

    def test_lob_sets_must_match(self):
        """[CHK-007] Every file must list the same LoBs

        Purpose: the R tool stopped with a generic "Volontary crash"; Python names the file and
            the LoBs concerned.
        Source: R coherence checks (1-datatreatment.R "Check of the names of the Lobs").
        Expected: CHK-LOB-SETS naming the missing LoB and the file, for a LoB missing from the
            miss factors, from Distributions_LoB.csv, and for an extra LoB in the correlation.
        """
        text = "LoBName,MissFactor\nHull,0\nLiability,0.25\n"
        _, log = self.issues(raw_files={"Multiline_miss_factors.csv": text})
        self.expect(log, "CHK-LOB-SETS", text="Property")
        text = "LoBName,Distribution\nHull,Lognormale\nLiability,Weibull\n"
        _, log = self.issues(raw_files={"Distributions_LoB.csv": text})
        issue = self.expect(log, "CHK-LOB-SETS", text="Property")[0]
        self.check_equal("file named", issue.file, "Distributions_LoB.csv")
        corr = default_correlation(["Hull", "Liability", "Property", "Motor"])
        _, log = self.issues(correlation=corr, order={"corr": ["Hull", "Liability", "Property", "Motor"]})
        self.expect(log, "CHK-LOB-SETS", text="Motor")

    def test_lob_cannot_be_scenario_and_custom(self):
        """[CHK-008] A LoB cannot be both a scenario LoB and a custom LoB

        Purpose: ambiguous severity definition.
        Source: R inputs (scenario and custom files are complementary, R bug #2 on mixed files).
        Expected: CHK-LOB-BOTH naming the LoB.
        """
        custom = {"Hull": BASE_CUSTOM["Cargo"]}
        _, log = self.issues(custom=custom, correlation=default_correlation(sorted(BASE_LOBS)))
        self.expect(log, "CHK-LOB-BOTH", text="Hull")

    def test_miss_factor_range(self):
        """[CHK-009] Miss factors must lie in [0, 1)

        Purpose: a miss factor of 1 means the LoB is never hit; negative or > 1 values are typos.
        Source: technical documentation (miss factor = probability that an event misses the LoB).
        Expected: CHK-MISS-FACTOR for 1, 1.5 and -0.1; no error for 0 and 0.99.
        """
        for value, error in ((1.0, True), (1.5, True), (-0.1, True), (0.0, False), (0.99, False)):
            lobs = modified_lobs(Property={"mf": value, "rp1": 1000, "rp2": 5000})
            _, log = self.issues(lobs=lobs)
            self.check_equal(f"miss factor {value}: error", "CHK-MISS-FACTOR" in log.codes("ERROR"), error)

    # ------------------------------------------------------------------ correlation

    def test_correlation_shape(self):
        """[CHK-010] The correlation matrix must be square with the same LoBs in rows and columns

        Purpose: rows and columns must describe the same LoBs.
        Source: R reads row names from the first column (1-datatreatment.R).
        Expected: CHK-CORR-SHAPE when a row label differs from the column labels.
        """
        corr = ",Hull,Liability,Property\nHull,1,0.5,0.5\nLiability,0.5,1,0.5\nMotor,0.5,0.5,1\n"
        _, log = self.issues(raw_files={"Multiline_severity_correlation_matrix.csv": corr})
        self.expect(log, "CHK-CORR-SHAPE")

    def test_correlation_symmetry_diagonal_range(self):
        """[CHK-011] Correlations must be symmetric, with a unit diagonal and values in [-1, 1]

        Purpose: an asymmetric or out-of-range matrix is a typing error; R used it silently.
        Source: definition of a correlation matrix.
        Expected: CHK-CORR-SYMMETRY naming the pair, CHK-CORR-DIAGONAL naming the LoB,
            CHK-CORR-RANGE naming the cell.
        """
        names = sorted(BASE_LOBS)
        corr = default_correlation(names)
        corr["Hull"]["Property"] = 0.7
        _, log = self.issues(correlation=corr)
        self.expect(log, "CHK-CORR-SYMMETRY", text="Hull/Property")
        corr = default_correlation(names)
        corr["Liability"]["Liability"] = 0.9
        _, log = self.issues(correlation=corr)
        self.expect(log, "CHK-CORR-DIAGONAL", text="Liability")
        corr = default_correlation(names)
        corr["Hull"]["Liability"] = corr["Liability"]["Hull"] = 1.5
        _, log = self.issues(correlation=corr)
        self.expect(log, "CHK-CORR-RANGE", text="Hull/Liability")

    def test_correlation_positive_semi_definite(self):
        """[CHK-012] Inconsistent correlations (not positive semi-definite) are rejected

        Purpose: the Gaussian copula needs a Cholesky decomposition; a non positive semi-definite
            matrix cannot be simulated.
        Source: technical documentation (Gaussian copula, Cholesky decomposition).
        Expected: CHK-CORR-PSD for rho(A,B) = rho(A,C) = 0.9 and rho(B,C) = -0.9 (smallest
            eigenvalue < 0); no error for a 100% correlated pair (eigenvalue 0).
        """
        names = sorted(BASE_LOBS)
        corr = default_correlation(names, 0.9)
        corr["Liability"]["Property"] = corr["Property"]["Liability"] = -0.9
        _, log = self.issues(correlation=corr)
        self.expect(log, "CHK-CORR-PSD")
        corr = default_correlation(names, 0.5)
        corr["Hull"]["Liability"] = corr["Liability"]["Hull"] = 1.0
        _, log = self.issues(correlation=corr)
        self.check_true("100% pair accepted", "CHK-CORR-PSD" not in log.codes(), sorted(log.codes()))

    # ------------------------------------------------------------------ scenarios

    def test_scenario_values(self):
        """[CHK-013] Scenario values must be ordered: threshold < loss 1 < loss 2 <= PML, 1 < RP1 < RP2

        Purpose: inconsistent scenarios produce meaningless fits; R did not check them.
        Source: technical documentation (two OEP points above the threshold, PML cap).
        Expected: one CHK-SCENARIO-VALUES error per broken rule, on the right LoB; a warning
            (not an error) when the PML equals the loss at RP2.
        """
        broken = {
            "negative threshold": {"threshold": -1},
            "RP1 <= 1": {"rp1": 1},
            "RP2 <= RP1": {"rp2": 20},
            "loss 1 <= threshold": {"loss1": 1e6},
            "loss 2 <= loss 1": {"loss2": 5e6},
            "PML < loss 2": {"pml": 3e7},
        }
        for label, change in broken.items():
            _, log = self.issues(lobs=modified_lobs(Hull=change))
            errors = [i for i in log.errors if i.code == "CHK-SCENARIO-VALUES" and i.location == "Hull"]
            self.check_equal(f"{label}: errors on Hull", len(errors), 1)
        _, log = self.issues(lobs=modified_lobs(Hull={"pml": 4e7}))
        self.expect(log, "CHK-SCENARIO-VALUES", severity="WARNING", location="Hull")
        self.check_equal("PML = loss 2: no error", log.errors, [])

    def test_infeasible_scenario_poisson(self):
        """[CHK-014] A scenario rarer-than-possible return period is rejected (Poisson)

        Purpose: R accepted infeasible scenarios silently (test case mixed/Health-PA-WC,
            WorkersComp RP1 = 50 with frequency 0.04 and miss factor 0.5: fitting error 0.34,
            simulated RP1 loss 0). Python must stop with an explanation.
        Source: R run of 2026-12-20 (mixed case, first version); OEP of the smallest loss =
            1 - exp(-lambda (1 - mf)), technical documentation frequency section.
        Expected: CHK-FEASIBILITY error for RP1 = 50, minimum return period 50.50 years in the
            message; no error for RP1 = 75.
        """
        lambda_lob = 0.04 * (1 - 0.5)
        rp_min = 1 / (1 - math.exp(-lambda_lob))
        self.check_close("minimum return period (independent formula)", rp_min, 50.5017, abs_tol=1e-4)
        params = {"frequency_mean": 0.04, "frequency_variance": 0.04}
        one_lob = {"WorkersComp": WORKERS_COMP}
        _, log = self.issues(parameters=params, lobs=one_lob, correlation=default_correlation(["WorkersComp"]))
        issue = self.expect(log, "CHK-FEASIBILITY", location="WorkersComp")[0]
        self.check_true("message gives the minimum return period", "50.5" in issue.message, issue.message)
        lobs = {"WorkersComp": {**WORKERS_COMP, "rp1": 75}}
        _, log = self.issues(parameters=params, lobs=lobs, correlation=default_correlation(["WorkersComp"]))
        self.check_equal("RP1 = 75: errors", [i.describe() for i in log.errors], [])

    def test_infeasible_scenario_negative_binomial(self):
        """[CHK-015] Feasibility uses the thinned Negative Binomial frequency

        Purpose: with an over-dispersed frequency the probability of at least one event is
            lower than with a Poisson of the same mean; the check must use the right law.
        Source: thinned NegBin (technical documentation): mean 0.08, variance 0.16, mf 0.5 ->
            p = 2/3, r = 0.08, P(N >= 1) = 1 - p^r.
        Expected: minimum return period 31.33 years: RP1 = 30 rejected (it would pass with a
            Poisson of the same mean, minimum 25.5), RP1 = 40 accepted without warning.
        """
        p, r = (0.04 / 0.06), 0.08
        rp_min = 1 / (1 - p ** r)
        self.check_close("minimum return period (independent formula)", rp_min, 31.33, abs_tol=0.01)
        params = {"frequency_mean": 0.08, "frequency_variance": 0.16}
        for rp1, error in ((30, True), (40, False)):
            lobs = {"WorkersComp": {**WORKERS_COMP, "rp1": rp1}}
            _, log = self.issues(parameters=params, lobs=lobs, correlation=default_correlation(["WorkersComp"]))
            self.check_equal(f"RP1 = {rp1}: error", "CHK-FEASIBILITY" in log.codes("ERROR"), error)
            if not error:
                self.check_equal(f"RP1 = {rp1}: warnings", log.warnings, [])

    # ------------------------------------------------------------------ laws and custom

    def test_severity_laws(self):
        """[CHK-017] Unknown severity laws are rejected; Pareto Right Truncated is flagged

        Purpose: a misspelt law must be reported; Pareto RT is kept for compatibility only
            (migration decision: one free parameter, cannot match two scenarios).
        Source: R law names; migration decision of 2026-12-20 (keep Pareto RT with a warning,
            remove it later).
        Expected: CHK-LAW error for "Gamma" and for "Custom" in Distributions_LoB.csv;
            CHK-PARETO-RT warning (no error) for Pareto Right Truncated.
        """
        for law in ("Gamma", "Custom"):
            _, log = self.issues(lobs=modified_lobs(Property={"law": law}))
            self.expect(log, "CHK-LAW", location="Property")
        _, log = self.issues(lobs=modified_lobs(Property={"law": "Pareto Right Truncated"}))
        self.expect(log, "CHK-PARETO-RT", severity="WARNING", location="Property")
        self.check_equal("Pareto RT: errors", log.errors, [])

    def test_custom_table(self):
        """[CHK-018] Custom percentile tables must be well formed

        Purpose: the custom severity is a quantile function interpolated in the table; it must
            be increasing and cover the levels 0 to 1.
        Source: R custom fit (2-fit_custom.R, linear interpolation of the percentile table;
            last row used as PML).
        Expected: CHK-CUSTOM-TABLE for non-increasing levels, levels not ending at 1, and
            decreasing losses.
        """
        header = "Percentile,Cargo\n"
        tables = {
            "levels not increasing": "0,1\n0.5,2\n0.4,3\n1,4\n",
            "levels not ending at 1": "0,1\n0.5,2\n0.9,3\n",
            "decreasing losses": "0,1\n0.5,3\n1,2\n",
        }
        for label, body in tables.items():
            _, log = self.issues(custom=BASE_CUSTOM, raw_files={"Multiline_loss_custom.csv": header + body})
            self.check_true(f"{label}: CHK-CUSTOM-TABLE", "CHK-CUSTOM-TABLE" in log.codes("ERROR"),
                            [i.describe() for i in log.issues])

    # ------------------------------------------------------------------ parameters

    def test_parameter_values(self):
        """[CHK-019] Invalid peril parameters are reported with the parameter name

        Purpose: wrong identification or frequency values must be caught before any calculation.
        Source: parameter specifications (multiline/inputs/parameters.py) and referential lists
            (multiline/common/referential.py, from the R tool).
        Expected: CHK-PARAM-VALUE for an unknown peril and a negative frequency; CHK-PARAM-
            MISSING for an empty peril; a CHK-FREQUENCY warning (Poisson used) when the
            variance is below the mean.
        """
        _, log = self.issues(parameters={"peril": "Volcano", "frequency_mean": -0.1})
        locations = {i.location for i in log.errors if i.code == "CHK-PARAM-VALUE"}
        self.check_equal("invalid parameters", locations, {"parameter 'Peril'", "parameter 'Annual mean'"})
        _, log = self.issues(parameters={"peril": None})
        self.expect(log, "CHK-PARAM-MISSING", location="parameter 'Peril'")
        _, log = self.issues(parameters={"frequency_mean": 0.1, "frequency_variance": 0.05})
        self.expect(log, "CHK-FREQUENCY", severity="WARNING")
        self.check_equal("variance < mean: errors", log.errors, [])

    def test_entity_zone_currency_are_free(self):
        """[CHK-024] Entity, zone and currency are free values, without error nor warning

        Purpose: the user is free to choose the entity, zone and currency; the lists are only
            suggestions.
        Source: user decision of 2026-12-20 ("the user is free to set the currency / zone /
            entity he wants": no error, no warning); multiline.referential.FREE_PARAMETERS.
        Expected: no issue for AXA XL in EUR with zone France, nor for values outside the lists
            (AXA Canada, Canada, CAD), which are used as their own codes in the catfile name
            (AXACanada, Canada, CAD); a value with no letter or digit is rejected (no code).
        """
        from multiline.inputs.checks import catfile_name

        _, log = self.issues(parameters={"entity": "AXA XL", "currency": "EUR - Euro", "zone": "France"})
        self.check_equal("AXA XL, EUR, France: issues", [i.describe() for i in log.issues], [])
        peril, log = self.issues(parameters={"entity": "AXA Canada", "zone": "Canada", "currency": "CAD"})
        self.check_equal("values outside the lists: issues", [i.describe() for i in log.issues], [])
        self.check_equal("codes", (peril.parameters.entity_code, peril.parameters.zone_code,
                                   peril.parameters.currency_code), ("AXACanada", "Canada", "CAD"))
        self.check_equal("catfile name", catfile_name(peril.parameters), "2027_AXACanada_AV_XX_CAD_Canada.csv")
        _, log = self.issues(parameters={"currency": "€€"})
        self.expect(log, "CHK-PARAM-VALUE", location="parameter 'Currency'")

    def test_event_ids(self):
        """[CHK-020] The event ID range must be valid and large enough

        Purpose: event IDs must be unique in the catfile; a too small range would make the
            catfile unusable in ReMetrica.
        Source: R parameters EventIDMin / EventIDMax; catfile event count ~ catfile years x
            frequency.
        Expected: CHK-EVENT-IDS error when the last ID is not above the first, and when the
            range (1,000 IDs) is below the expected number of catfile events (50,000 years x
            0.1 = 5,000 events).
        """
        _, log = self.issues(parameters={"first_event_id": 10, "last_event_id": 10})
        self.expect(log, "CHK-EVENT-IDS")
        peril, log = self.issues(parameters={"last_event_id": 1000})
        perils = {"peril": (peril, log)}
        check_run_inputs(RunSettings(), perils)
        self.expect(log, "CHK-EVENT-IDS", text="too small")

    def test_r_input_folder_is_refused(self):
        """[CHK-021] An input folder of the R tool is refused with the conversion hint

        Purpose: the tool reads the current format only (decision of 2026-12-23); an entity
            giving its R input folder must be told how to convert it, not get odd errors.
        Source: tool/convert_r_inputs.py; R user_choice/user_choice_parameters.xlsx.
        Expected: an R input folder (no parameters.xlsx) -> no run settings, CHK-RUN-SETTINGS
            error pointing to convert_r_inputs.py; an R peril folder copied into a current input
            folder without its row of the Perils sheet -> CHK-PERIL-NOT-LISTED pointing to
            convert_r_inputs.py, its user_choice file not read.
        """
        folder = write_peril(self.folder / "r_inputs" / "Aviation", legacy=True)
        (folder.parent / "parameters.xlsx").unlink(missing_ok=True)
        log = IssueLog()
        self.check_equal("R folder: no run settings", read_run_settings(folder.parent, log), None)
        self.expect(log, "CHK-RUN-SETTINGS", text="not found")
        self.check_true("R folder: conversion hint", "convert_r_inputs" in log.errors[0].hint, log.errors[0].hint)

        _, log = self.issues(legacy=True)
        self.expect(log, "CHK-PERIL-NOT-LISTED")
        self.check_true("R peril: conversion hint", "convert_r_inputs" in log.errors[0].hint, log.errors[0].hint)

    def test_catfile_names_must_differ(self):
        """[CHK-022] Two perils cannot write the same catfile

        Purpose: the catfile name is built from year, entity, peril, currency and zone; two perils with the same values would overwrite each other's catfile.
        Source: R catfile name <year>_<entity>_<legal entity>_<peril>_XX_<currency>_<zone>.csv
            (4-create_output.R), without the legal entity (removed by the migration decision of
            2026-12-20).
        Expected: CHK-CATFILE-NAME on both perils; no error when the zones differ.
        """
        first, log_a = self.issues()
        second, log_b = self.issues()
        perils = {"a": (first, log_a), "b": (second, log_b)}
        check_run_inputs(RunSettings(), perils)
        self.expect(log_a, "CHK-CATFILE-NAME")
        self.expect(log_b, "CHK-CATFILE-NAME")
        third, log_c = self.issues(parameters={"zone": "WORLDWIDE"})
        first, log_a = self.issues()
        check_run_inputs(RunSettings(), {"a": (first, log_a), "c": (third, log_c)})
        self.check_equal("different zones: errors", log_a.errors + log_c.errors, [])

    def test_run_settings_checks(self):
        """[CHK-023] Invalid run settings are reported

        Purpose: the downsizing keeps one simulated year out of k; the simulated years must be a
            multiple of the catfile years.
        Source: R downsizing (3-random_loss_generator.R: seq(..., by = N / n)).
        Expected: CHK-RUN-SETTINGS error for 1,000,000 / 30,000 years and for catfile years
            above simulated years; CHK-PARAM-VALUE for non-integer simulated years and an unknown
            plots value.
        """
        cases = {
            "not a multiple": ({"simulated_years": 1_000_000, "catfile_years": 30_000}, "CHK-RUN-SETTINGS"),
            "catfile > simulated": ({"simulated_years": 10_000, "catfile_years": 50_000}, "CHK-RUN-SETTINGS"),
            "simulated years not a whole number": ({"simulated_years": 1_000_000.5}, "CHK-PARAM-VALUE"),
            "unknown plots value": ({"plots": "Maybe"}, "CHK-PARAM-VALUE"),
        }
        for label, (values, code) in cases.items():
            folder = self.folder / label.replace(" ", "_")
            folder.mkdir()
            write_run_settings(folder, values)
            log = IssueLog()
            settings = read_run_settings(folder, log)
            self.check_equal(f"{label}: settings rejected", settings, None)
            self.expect(log, code)


    def test_perils_sheet_rows(self):
        """[CHK-025] Rows of the Perils sheet are checked against the peril folders

        Purpose: with one parameters.xlsx for the whole run, a typo in a folder name, a row
            filled twice or a forgotten folder must be reported, never silently ignored.
        Source: migration decision of 2026-12-21 (single parameters.xlsx, one Perils row per
            peril folder); multiline/inputs/reading.py (read_parameters, check_listed_folders).
        Expected: run-level errors located by Excel row: CHK-PERIL-ROW for a row with values
            but no folder and for a folder listed twice; CHK-PERIL-FOLDER for a listed folder
            that does not exist and for a listed folder without Multiline_miss_factors.csv;
            the valid peril still loads without error.
        """
        inputs = self.folder / "inputs"
        write_peril(inputs / "Aviation", listed=False)
        (inputs / "Empty").mkdir()
        row = {"folder": "Aviation", **BASE_PARAMETERS}
        build_parameters_workbook(inputs / "parameters.xlsx", {}, [
            row,                                   # PERILS_FIRST_ROW
            {**row, "folder": None},               # + 1: values without folder
            row,                                   # + 2: listed twice
            {**row, "folder": "Ghost"},            # + 3: folder not found
            {**row, "folder": "Empty"},            # + 4: folder without CSV
        ])
        run_log = IssueLog()
        workbook, settings, perils = load_folder(inputs, run_log)
        first = PERILS_FIRST_ROW
        self.expect(run_log, "CHK-PERIL-ROW", text="without a peril folder", location=f"row {first + 1}")
        self.expect(run_log, "CHK-PERIL-ROW", text=f"already listed in row {first}", location=f"row {first + 2}")
        self.expect(run_log, "CHK-PERIL-FOLDER", text="not found", location=f"row {first + 3}")
        self.expect(run_log, "CHK-PERIL-FOLDER", text="holds no Multiline_miss_factors.csv", location=f"row {first + 4}")
        self.check_equal("run-level errors", len(run_log.errors), 4)
        peril, log = perils["Aviation"]
        self.check_true("valid peril loaded", peril is not None, [i.describe() for i in log.issues])

    def test_unreadable_parameters_workbook(self):
        """[CHK-026] An unreadable parameters.xlsx is reported without crash

        Purpose: a corrupted workbook or a deleted sheet must give a clear message, not a
            Python traceback.
        Source: migration requirement (controls that avoid useless crashes); multiline/inputs/reading.py
            (read_parameters).
        Expected: CHK-FILE-FORMAT error naming parameters.xlsx and no run settings, for a
            text file saved as parameters.xlsx and for a workbook without its Perils sheet.
        """
        import openpyxl

        corrupted = self.folder / "corrupted"
        corrupted.mkdir()
        (corrupted / "parameters.xlsx").write_text("not an Excel file", encoding="utf-8")
        no_sheet = self.folder / "no_sheet"
        build_parameters_workbook(no_sheet / "parameters.xlsx")
        workbook = openpyxl.load_workbook(no_sheet / "parameters.xlsx")
        del workbook["Perils"]
        workbook.save(no_sheet / "parameters.xlsx")
        for label, folder in (("corrupted file", corrupted), ("missing Perils sheet", no_sheet)):
            log = IssueLog()
            self.check_equal(f"{label}: no settings", read_run_settings(folder, log), None)
            matches = self.expect(log, "CHK-FILE-FORMAT")
            self.check_equal(f"{label}: file named", matches[0].file, "parameters.xlsx")


if __name__ == "__main__":
    unittest.main()
