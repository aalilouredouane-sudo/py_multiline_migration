"""Calibration of the LoB severities on their scenarios (phase 3)."""

import csv
import math
import tempfile
import warnings
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from multiline.common.issues import IssueLog
from multiline.common.model import Scenario, SeverityLaw
from multiline.frequency.laws import (FrequencyModel, NEGATIVE_BINOMIAL, POISSON, minimum_return_period,
                                      peril_frequency, thin)
from multiline.inputs.reading import load_peril
from multiline.run.orchestration import run
from multiline.severity.fitting import (CLOSED_FORM, FIT_FUNCTIONS, FitError, NELDER_MEAD, _Table, calibrate_lob,
                                        calibrate_peril, fit_law, fit_negbin_gpd, fitted_return_periods)
from multiline.severity.laws import Custom
from multiline.severity.oep import oep_loss, oep_return_period
from multiline.severity.optimizer import nelder_mead
from converted_inputs import converted_test_cases
from tests.builders import BASE_CUSTOM, modified_lobs, write_peril
from tests.evidence import TraceableTestCase

DATA_DIR = Path(__file__).resolve().parent / "data"
R_REFERENCE = DATA_DIR / "r_reference"
R_CALIBRATION = R_REFERENCE / "calibration"
R_LAW_NAMES = {"Lognormale": SeverityLaw.LOGNORMAL, "Weibull": SeverityLaw.WEIBULL,
               "Pareto Right Truncated": SeverityLaw.PARETO_RT, "Generalized Pareto": SeverityLaw.GPD}
R_SLOTS = {SeverityLaw.LOGNORMAL: ("meanlog", "sdlog"), SeverityLaw.WEIBULL: ("shape", "scale"),
           SeverityLaw.PARETO_RT: ("alpha",), SeverityLaw.GPD: ("ksi", "sigma")}
PARAMETER_REL_TOL = 1e-10
ERROR_TOL = 1e-8     # fitting errors: last-digit differences of dnbinom / qnorm between R and scipy

# Same functions as validation/parity/dump_r_optim.R
OPTIM_CASES = {
    "rosenbrock": (lambda x: 100 * (x[1] - x[0] ** 2) ** 2 + (1 - x[0]) ** 2, [-1.2, 1.0]),
    "one_dimension": (lambda x: (math.exp(x[0]) - 0.7) ** 2 + 3, [0.0]),
    "infinite_region": (lambda x: math.inf if x[0] < 0 else (x[0] - 2) ** 2 + (x[1] + 1) ** 4, [1.0, 1.0]),
    "three_dimensions": (lambda x: float(np.add.accumulate((x - np.array([1.0, 2.0, 3.0])) ** 2
                                                           * np.array([1.0, 10.0, 100.0]))[-1]) + math.sin(x[0]),
                         [0.0, 0.0, 0.0]),
    "shrink": (lambda x: abs(x[0]) + abs(x[1] - 1) * 3, [5.0, -4.0]),
    "zero_start": (lambda x: (x[0] - 0.3) ** 2 + (x[1] + 0.2) ** 2 + 1, [0.0, 0.0]),
    "multi_modal": (lambda x: float(np.add.accumulate(np.sin(3 * x) + x ** 2 / 10)[-1]), [4.0, -3.0, 2.0, 7.0]),
    "evaluation_limit": (lambda x: float(np.add.accumulate((x - np.arange(1.0, 9.0)) ** 2
                                                           * np.arange(1.0, 9.0) ** 3)[-1]), [0.0] * 8),
    "zero_minimum": (lambda x: (x[0] - 0.3) ** 2 + (x[1] + 0.2) ** 2, [0.0, 0.0]),
    "rosenbrock_default": (lambda x: 100 * (x[1] - x[0] ** 2) ** 2 + (1 - x[0]) ** 2, [-1.2, 1.0]),
    "zero_at_start": (lambda x: (x[0] - x[1]) ** 2 + abs(x[0] + x[1]) / 4, [0.0, 0.0]),
}


def unhex(text):
    return {"NA": math.nan, "Inf": math.inf, "-Inf": -math.inf, "": math.nan}[text] if text in (
        "NA", "Inf", "-Inf", "") else float.fromhex(text)


def frozen_cases():
    cases = pd.read_csv(R_CALIBRATION / "cases.csv", dtype=str, keep_default_na=False).set_index("id")
    fits = pd.read_csv(R_CALIBRATION / "r_fits.csv", dtype=str, keep_default_na=False)
    return cases, fits


def case_inputs(case):
    kind = POISSON if case["frequency"] == "Poisson" else NEGATIVE_BINOMIAL
    frequency = FrequencyModel(kind, unhex(case["mean"]), unhex(case["variance"]))
    scenario = Scenario(*(unhex(case[c]) for c in ("threshold", "rp1", "loss1", "rp2", "loss2", "pml")))
    return frequency, scenario


def r_port(law, scenario, frequency):
    """Python port run exactly as R (R's starting point for the NegBin GPD fallback)."""
    table = _Table(scenario)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            if law is SeverityLaw.GPD and frequency.distribution == NEGATIVE_BINOMIAL:
                return "OK", *fit_negbin_gpd(table, frequency, as_r=True)
            return "OK", *FIT_FUNCTIONS[frequency.distribution][law](table, frequency)
        except FitError as error:
            return "ERROR", [], str(error)


def r_test_run_perils():
    """(case, peril, PerilInputs, severity_fits table) of every R test run with fitted LoBs."""
    for reference in sorted(R_REFERENCE.glob("*/*/severity_fits.csv")):
        table = pd.read_csv(reference)
        if table.empty:
            continue
        case, peril_name = reference.parts[-3], reference.parts[-2]
        peril = load_peril(converted_test_cases() / case / peril_name)
        yield case, peril_name, peril[0] if isinstance(peril, tuple) else peril, table


class TestNelderMead(TraceableTestCase):
    def test_port_of_r_optim(self):
        """[CAL-001] The Nelder-Mead minimiser is a bit-for-bit port of R's optim()

        Purpose: the R tool calibrates with optim (Nelder-Mead); a different minimiser (e.g.
            scipy) would end at other parameters. The port must follow R exactly: same
            simplex, moves, stopping rule, evaluation count and convergence code.
        Source: R src/appl/optim.c (nmmin); frozen R results tests/data/r_reference/calibration/
            optim.csv (validation/parity/dump_r_optim.R): 11 cases, 1 to 8 dimensions, infinite values,
            zero start, evaluation limit, and R's default abstol (-Inf) on zero minima (one
            at the start) to check the relative stopping rule.
        Expected: identical doubles for the point and the value, identical number of
            evaluations and convergence code (0, or 1 at the 500-evaluation limit).
        """
        reference = pd.read_csv(R_CALIBRATION / "optim.csv", dtype=str)
        self.check_equal("cases frozen", sorted(reference["case"]), sorted(OPTIM_CASES))
        for row in reference.itertuples(index=False):
            function, start = OPTIM_CASES[row.case]
            result = nelder_mead(function, start, abstol=float(row.abstol))
            self.check_equal(f"{row.case}: point (hex)", [float(v).hex() for v in result.x],
                             [float.fromhex(v).hex() for v in row.x.split(";")])
            self.check_equal(f"{row.case}: value (hex)", result.value.hex(), float.fromhex(row.value).hex())
            self.check_equal(f"{row.case}: evaluations", result.evaluations, int(row.evaluations))
            self.check_equal(f"{row.case}: convergence code", result.convergence, int(row.convergence))


class TestParityWithR(TraceableTestCase):
    def test_fits_of_the_r_test_runs(self):
        """[CAL-002] Every severity fitted by R in the test runs is found again by Python

        Purpose: parity of the calibration on real runs of the R tool: all four laws of
            every scenario LoB, with Poisson and Negative Binomial frequencies.
        Source: R fits extracted from the RData of the test runs
            (tests/data/r_reference/<case>/<peril>/severity_fits.csv, validation/parity/dump_r_fits.R).
        Expected: every parameter within 1e-12 (relative; the CSV keeps 15 digits) and the
            displayed fitting error (rounded to 0.01) identical, for 126 parameters.
        """
        count = 0
        for case, peril_name, peril, table in r_test_run_perils():
            frequency = peril_frequency(peril.parameters.frequency_mean, peril.parameters.frequency_variance)
            for lob_name, rows in table.groupby("lob"):
                lob = peril.lobs[lob_name]
                calibration = calibrate_lob(lob, thin(frequency, lob.miss_factor))
                for model, model_rows in rows.groupby("model"):
                    if "Custom" in model:
                        continue
                    law = R_LAW_NAMES[model.split(" - ")[1]]
                    fit = calibration.fits[law]
                    parameters = fit.severity.parameters()
                    for slot in R_SLOTS[law]:
                        expected = float(model_rows.loc[model_rows["parameter"] == slot, "value"].iloc[0])
                        self.check_close(f"{case}/{peril_name}/{lob_name} {law.value} {slot}", parameters[slot],
                                         expected, rel_tol=1e-12)
                        count += 1
                    self.check_equal(f"{case}/{peril_name}/{lob_name} {law.value} displayed error",
                                     fit.rounded_error, float(model_rows["fitting_error"].iloc[0]))
        self.check_equal("parameters compared", count, 126)

    def test_grid_of_scenarios(self):
        """[CAL-003] The fitting functions match R on a grid of scenarios, fallbacks included

        Purpose: the test runs only use the closed forms (and Nelder-Mead for the Pareto
            RT); the Nelder-Mead fallbacks and the failures must match R too.
        Source: frozen R results on 240 scenario cases x 4 laws (tests/data/r_reference/
            calibration, validation/parity/dump_r_calibration.py): 10 Poisson and Negative Binomial
            frequencies, feasible and infeasible scenarios, Loss2 = PML.
        Expected: same status (fit or error) as R, parameters within 1e-10 (relative) and
            fitting errors within 1e-8 x max(1, |R error|); the only exceptions are the
            documented ones: infeasible scenarios (rejected by Python before any fit) where
            R's Nelder-Mead depends on last-digit differences, and the Pareto RT with
            Loss2 = PML, where R returns rounding noise and Python stops.
        """
        cases, fits = frozen_cases()
        counts = {"equal": 0, "both fail": 0, "infeasible": 0, "Pareto RT at the PML": 0, "closed form": 0,
                  "Nelder-Mead": 0}
        unexplained = []
        for record in fits.itertuples(index=False):
            case = cases.loc[record.id]
            frequency, scenario = case_inputs(case)
            law = SeverityLaw(record.law)
            status, values, method = r_port(law, scenario, frequency)
            r_values = [unhex(v) for v in (record.v1, record.v2, record.v3) if v != ""]
            equal = status == record.status and (status == "ERROR" or (
                max(abs(p - r) / max(abs(r), 1e-300) if p != r else 0.0 for p, r in zip(values[:-1], r_values[:-1]))
                <= PARAMETER_REL_TOL
                and (values[-1] == r_values[-1] or abs(values[-1] - r_values[-1]) <= ERROR_TOL * max(1, abs(r_values[-1])))))
            if equal:
                counts["both fail" if status == "ERROR" else "equal"] += 1
                if status == "OK":
                    counts[method] += 1
            elif min(scenario.return_period_1, scenario.return_period_2) <= minimum_return_period(frequency):
                counts["infeasible"] += 1
            elif law is SeverityLaw.PARETO_RT and scenario.loss_2 >= scenario.pml and status == "ERROR":
                counts["Pareto RT at the PML"] += 1
            else:
                unexplained.append((record.id, law.value, record.status, status))
        self.check_equal("fits compared", len(fits), 960)
        self.check_equal("unexplained differences", unexplained, [])
        self.check_true("closed forms and Nelder-Mead both exercised",
                        counts["closed form"] > 0 and counts["Nelder-Mead"] > 0, str(counts))
        self.check_true("same failures as R exercised", counts["both fail"] > 0, str(counts))

    def test_scenarios_of_the_r_test_runs_are_reproduced(self):
        """[PAR-002] The chosen laws of the R test runs reproduce their scenarios exactly

        Purpose: close the investigation of the 5 % gap seen in R on Liability_General
            (GPD, miss factor 0.5, RP 50): the gap must come from the simulation, not from
            the calibration.
        Source: R test runs (multi_lob/Construction scenario_backtest.csv: simulated loss
            2.849 M at RP 50 for a scenario of 3 M); fitted laws recomputed by Python.
        Expected: for every scenario LoB whose law is Lognormal, Weibull or GPD, the fitted
            OEP puts Loss1 and Loss2 at RP1 and RP2 within 1e-9; the R simulated loss of
            Liability_General corresponds to a return period within 2 % of 50 (Monte Carlo
            noise amplified by a steep OEP curve near the smallest feasible RP, 40.5).
        """
        checked = 0
        for case, peril_name, peril, _ in r_test_run_perils():
            frequency = peril_frequency(peril.parameters.frequency_mean, peril.parameters.frequency_variance)
            for name, lob in peril.lobs.items():
                if lob.is_custom or lob.severity_law is SeverityLaw.PARETO_RT:
                    continue
                calibration = calibrate_lob(lob, thin(frequency, lob.miss_factor))
                rp1, rp2 = calibration.fitted_return_periods
                self.check_close(f"{case}/{peril_name}/{name} RP1", rp1, lob.scenario.return_period_1, rel_tol=1e-9)
                self.check_close(f"{case}/{peril_name}/{name} RP2", rp2, lob.scenario.return_period_2, rel_tol=1e-9)
                checked += 1
        self.check_true("LoBs checked", checked >= 15, f"{checked} LoBs")

        peril = load_peril(converted_test_cases() / "multi_lob" / "Construction")
        peril = peril[0] if isinstance(peril, tuple) else peril
        lob = peril.lobs["Liability_General"]
        frequency = thin(peril_frequency(peril.parameters.frequency_mean, peril.parameters.frequency_variance),
                         lob.miss_factor)
        calibration = calibrate_lob(lob, frequency)
        backtest = pd.read_csv(R_REFERENCE / "multi_lob" / "Construction" / "scenario_backtest.csv").set_index("LoB")
        simulated = backtest.loc["Liability_General", "Mod_Loss_RP1"] * 1e6
        rp_of_simulated = oep_return_period(frequency, calibration.severity, [simulated])[0]
        self.check_close("Liability_General: RP of the R simulated loss", rp_of_simulated, 50.0, rel_tol=0.02)
        slope = (oep_loss(frequency, calibration.severity, [51.0])[0]
                 - oep_loss(frequency, calibration.severity, [49.0])[0]) / 2 / 3e6 * 50
        self.check_true("Liability_General: 1 % on the RP moves the loss by more than 3 %", slope > 3.0,
                        f"elasticity {slope:.2f}")


class TestClosedForms(TraceableTestCase):
    def test_closed_forms_reproduce_feasible_scenarios(self):
        """[CAL-004] On feasible scenarios Lognormal, Weibull and GPD go exactly through both points

        Purpose: with two scenario points and two parameters, the closed forms must give a
            law whose OEP curve passes through both points; this is checked with the OEP of
            the oep module (independent of the fitting formulas), as losses at RP1 and RP2
            (well conditioned, unlike return periods near the end of a bounded GPD).
        Source: technical documentation (calibration on two OEP points); 2-fit_scenarios_
            poisson.R and 2-fit_scenarios_negbin.R (closed forms, Newton for the GPD).
        Expected: for 810 feasible scenarios (RP1 from 1.02 to 20 times the smallest feasible
            return period) x 3 frequencies x 3 laws, a closed form (no Nelder-Mead) and OEP
            losses at RP1 and RP2 within 1e-9 (relative) of Loss1 and Loss2.
        """
        checked = worst = 0
        for frequency in (FrequencyModel(POISSON, 0.08, 0.08), FrequencyModel(NEGATIVE_BINOMIAL, 0.08, 0.2),
                          FrequencyModel(POISSON, 0.025, 0.025)):
            rp_min = minimum_return_period(frequency)
            for k in (1.02, 1.05, 1.1, 1.25, 1.5, 2.0, 5.0, 20.0):
                for rp_ratio in (1.5, 2.0, 5.0, 20.0, 50.0):
                    for loss1, loss_ratio in ((1.05e6, 1.1), (1.2e6, 1.2), (2e6, 3.0), (5e6, 1.2), (1e7, 2.0),
                                              (5e7, 20.0), (1e6 + 1, 1e3), (3e6, 1.01), (1e8, 4.0)):
                        scenario = Scenario(1e6, k * rp_min, loss1, k * rp_min * rp_ratio, loss1 * loss_ratio,
                                            loss1 * loss_ratio * 5)
                        for law in (SeverityLaw.LOGNORMAL, SeverityLaw.WEIBULL, SeverityLaw.GPD):
                            fit = fit_law(law, scenario, frequency)
                            checked += 1
                            if not fit.ok or fit.method == NELDER_MEAD:
                                self.check_true(f"{law.value} {scenario}", False, f"{fit.method} {fit.message}")
                                continue
                            losses = oep_loss(frequency, fit.severity,
                                              [scenario.return_period_1, scenario.return_period_2])
                            gap = max(abs(losses[0] / scenario.loss_1 - 1), abs(losses[1] / scenario.loss_2 - 1))
                            worst = max(worst, gap)
                            if gap > 1e-9:
                                self.check_true(f"{law.value} {scenario}", False, f"gap {gap:.2e}")
        self.check_equal("fits checked", checked, 3240)
        self.check_close("largest relative gap between OEP losses and scenario losses", worst, 0.0, abs_tol=1e-9)

    def test_fitting_error_definition(self):
        """[CAL-005] The fitting error is the R one: sum of the squared return period gaps

        Purpose: the error is shown to the user to compare the laws; it must keep the R
            definition so that the values stay comparable with the past R runs.
        Source: 2-fit_scenarios_poisson.R / negbin.R (resid = (1 / OEP_fitted - RP)^2,
            summed); displayed value round(100 * error) / 100 (2-fit_scenarios.R).
        Expected: for Pareto RT fits (which do not go through the points) the error equals
            (fitted RP1 - RP1)^2 + (fitted RP2 - RP2)^2 computed from the OEP of the
            distributions module, within 1e-9 (relative), and the displayed error is the
            R rounding.
        """
        scenario = Scenario(2e5, 50.0, 1e6, 250.0, 4e6, 3e7)
        for frequency in (FrequencyModel(POISSON, 0.05, 0.05), FrequencyModel(NEGATIVE_BINOMIAL, 0.05, 0.08)):
            fit = fit_law(SeverityLaw.PARETO_RT, scenario, frequency)
            rp1, rp2 = fitted_return_periods(frequency, fit.severity, [scenario.loss_1, scenario.loss_2])
            expected = (rp1 - 50.0) ** 2 + (rp2 - 250.0) ** 2
            self.check_close(f"{frequency.distribution}: error", fit.error, expected, rel_tol=1e-9)
            self.check_equal(f"{frequency.distribution}: displayed error", fit.rounded_error,
                             round(100 * fit.error) / 100)
            self.check_true(f"{frequency.distribution}: Pareto RT misses the scenarios", fit.error > 1.0,
                            f"{fit.error:.2f}")
            self.check_equal(f"{frequency.distribution}: method", fit.method, NELDER_MEAD)


class TestFailures(TraceableTestCase):
    def test_failed_fits_are_reported_not_raised(self):
        """[CAL-006] A law that cannot be fitted is reported as failed with its reason

        Purpose: R dropped a failing law silently (try) and kept laws with meaningless
            parameters; Python must never crash and must say why a law is not available.
        Source: 2-fit_scenarios.R (try / Error = NA); R defects listed in validation/docs/r_bugs.md.
        Expected: a Pareto RT with Loss2 = PML fails ("Loss2 equals the PML"); a fitting
            function that stops gives a failed fit with its message; parameters that do not
            define a law (sigma < 0) give a failed fit ("do not define a valid law"); an
            infinite error gives a failed fit; nothing raises.
        """
        frequency = FrequencyModel(POISSON, 0.05, 0.05)
        at_pml = Scenario(1e6, 50.0, 5e6, 250.0, 2e7, 2e7)
        fit = fit_law(SeverityLaw.PARETO_RT, at_pml, frequency)
        self.check_true("Pareto RT with Loss2 = PML fails", not fit.ok and "Loss2 equals the PML" in fit.message,
                        fit.message)

        scenario = Scenario(1e6, 50.0, 5e6, 250.0, 2e7, 1e8)
        cases = {
            "fitting function stops": FitError("Nelder-Mead: function cannot be evaluated at initial parameters"),
            "invalid parameters": ([0.3, -5.0, 0.0], CLOSED_FORM),
            "infinite error": ([0.3, 5e6, math.inf], CLOSED_FORM),
        }
        expected = {"fitting function stops": "cannot be evaluated", "invalid parameters": "do not define a valid law",
                    "infinite error": "infinite fitting error"}
        for label, outcome in cases.items():
            def fake(table, freq, outcome=outcome):
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome
            with mock.patch.dict(FIT_FUNCTIONS[POISSON], {SeverityLaw.GPD: fake}):
                fit = fit_law(SeverityLaw.GPD, scenario, frequency)
            self.check_true(f"{label}: reported as failed", not fit.ok and expected[label] in fit.message, fit.message)

    def test_failed_chosen_law_stops_the_peril(self):
        """[CAL-007] A chosen law that cannot be fitted stops its peril with a clear message

        Purpose: R stopped the whole run with an obscure error ("argument is of length
            zero") when the chosen law had no fit; Python reports the LoB, the reason and
            the usable laws, and the other perils go on.
        Source: PS6_multiline_main_eframe_Local.R (fits[[ind]] with ind NULL); migration
            requirement (controls that avoid useless crashes).
        Expected: exit code 1; error CAL-FIT-FAILED on the LoB with a hint listing the
            laws that can be fitted; the peril is reported ERROR, the valid peril OK.
        """
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            write_peril(inputs / "good")
            write_peril(inputs / "bad", parameters={"zone": "Germany"},
                        lobs=modified_lobs(Hull={"law": "Pareto Right Truncated", "pml": 4e7}))
            output = Path(tmp) / "out"
            with self.assertLogs("multiline", level="INFO") as logs:
                exit_code = run(inputs, output_dir=output)
            self.check_equal("exit code", exit_code, 1)
            with open(output / "input_checks.csv", encoding="utf-8") as handle:
                rows = [row for row in csv.DictReader(handle) if row["code"] == "CAL-FIT-FAILED"]
            self.check_equal("CAL-FIT-FAILED rows (peril, LoB)", [(r["peril"], r["location"]) for r in rows],
                             [("bad", "Hull")])
            self.check_true("hint lists the usable laws", "Lognormal" in rows[0]["hint"], rows[0]["hint"])
            summary = [line for line in logs.output if line.startswith("INFO:multiline:  ")]
            self.check_true("bad peril ERROR", any("bad" in l and l.rstrip().endswith("ERROR") for l in summary), summary)
            self.check_true("good peril OK", any("good" in l and l.rstrip().endswith("OK") for l in summary), summary)

    def test_warning_when_the_chosen_law_misses_the_scenarios(self):
        """[CAL-008] A chosen law that does not reproduce the scenarios raises a warning

        Purpose: the Pareto RT has one free parameter and generally misses the scenarios
            (fitting errors up to 2,278 in the R test runs) without any message in R; the
            user must see by how much and which laws would reproduce the scenarios.
        Source: migration decision (keep the Pareto RT with a warning); R test runs
            (WorkersComp, Marine_PI).
        Expected: warning CAL-SCENARIO-GAP giving the fitted loss at each scenario return
            period, the return period at which the scenario loss is reached, and the laws
            reproducing both scenarios for a Pareto RT LoB; no warning for exact fits.
        """
        with tempfile.TemporaryDirectory() as tmp:
            peril_dir = write_peril(Path(tmp) / "inputs" / "peril",
                                    lobs=modified_lobs(Hull={"law": "Pareto Right Truncated"}))
            peril = load_peril(peril_dir)
            peril = peril[0] if isinstance(peril, tuple) else peril
            log = IssueLog()
            calibration = calibrate_peril(peril, log)
        warnings_ = [issue for issue in log.warnings if issue.code == "CAL-SCENARIO-GAP"]
        self.check_equal("LoBs with CAL-SCENARIO-GAP", [issue.location for issue in warnings_], ["Hull"])
        message = warnings_[0].message
        self.check_true("message gives the fitted loss and return period",
                        "at RP 20 instead of 5,000,000" in message and "is reached at RP" in message, message)
        self.check_true("hint names the exact laws", "Lognormal, Weibull, Generalized Pareto" in warnings_[0].hint,
                        warnings_[0].hint)
        self.check_equal("no error", log.errors, [])
        self.check_true("peril complete", calibration.complete)


class TestPeril(TraceableTestCase):
    def test_custom_lob_uses_its_table(self):
        """[CAL-009] A custom LoB takes its percentile table as severity, without fitting

        Purpose: custom LoBs bypass the scenario calibration; their table is the severity
            law and their frequency is thinned by their miss factor like the other LoBs.
        Source: 2-fit_custom.R (new("Custom", fit = table), thinned frequency).
        Expected: the severity is a Custom law with exactly the input table, no fit is
            attempted, the frequency is the thinned peril frequency.
        """
        with tempfile.TemporaryDirectory() as tmp:
            peril_dir = write_peril(Path(tmp) / "inputs" / "peril", custom=BASE_CUSTOM)
            peril = load_peril(peril_dir)
            peril = peril[0] if isinstance(peril, tuple) else peril
            calibration = calibrate_peril(peril, IssueLog())
        cargo = calibration.lobs["Cargo"]
        self.check_true("severity is Custom", isinstance(cargo.severity, Custom), type(cargo.severity).__name__)
        self.check_equal("losses of the table", list(cargo.severity.losses), list(peril.lobs["Cargo"].custom_losses))
        self.check_equal("percentiles of the table", list(cargo.severity.percentiles),
                         list(peril.lobs["Cargo"].custom_percentiles))
        self.check_equal("no fit attempted", cargo.fits, {})
        self.check_close("thinned frequency", cargo.frequency.mean, 0.1 * (1 - 0.1), rel_tol=1e-15)


class TestRBugs(TraceableTestCase):
    def test_negbin_gpd_fallback_start(self):
        """[BUG-005] The Negative Binomial GPD fallback starts from two values, not three

        Purpose: R starts Nelder-Mead from c(-0.5, Amount / 10), a 3-value vector (both
            scenario amounts): the search runs in 3 dimensions with a useless third one.
            Python starts from (log xi, sigma) = (-0.5, (mean(Loss) - threshold) / 10), as
            the Poisson GPD fallback does.
        Source: 2-fit_scenarios_negbin.R, fit.scenariosOEP.BinNeg.GPareto (par_start).
        Expected: with R's start the port reproduces R (CAL-003); the default start is two
            values; on the frozen infeasible Negative Binomial cases both are valid fits.
            The fallback is only reached by scenarios that Python rejects before any fit
            (CHK-FEASIBILITY), so the fix has no effect on the Python results.
        """
        cases, fits = frozen_cases()
        starts = []
        with mock.patch("multiline.severity.fitting._optim", side_effect=lambda f, s: starts.append(len(s)) or [0.0] * len(s)):
            for case_id in fits.loc[fits["law"] == "Generalized Pareto", "id"]:
                case = cases.loc[case_id]
                frequency, scenario = case_inputs(case)
                if frequency.distribution != NEGATIVE_BINOMIAL:
                    continue
                table = _Table(scenario)
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    _, method = fit_negbin_gpd(table, frequency, as_r=True)
                    if method == NELDER_MEAD:
                        fit_negbin_gpd(table, frequency)
        self.check_true("fallback reached on the frozen cases", len(starts) >= 2, f"{len(starts)} starts")
        self.check_equal("start sizes (R start, Python start)", sorted(set(zip(starts[::2], starts[1::2]))), [(3, 2)])

        fallback_cases = 0
        for case_id in fits.loc[fits["law"] == "Generalized Pareto", "id"]:
            frequency, scenario = case_inputs(cases.loc[case_id])
            if frequency.distribution != NEGATIVE_BINOMIAL:
                continue
            fit = fit_law(SeverityLaw.GPD, scenario, frequency)
            if fit.method == NELDER_MEAD:
                fallback_cases += 1
                self.check_true(f"{case_id}: fallback only on infeasible scenarios",
                                min(scenario.return_period_1, scenario.return_period_2)
                                <= minimum_return_period(frequency), str(scenario))
        self.check_true("fallback cases checked", fallback_cases > 0, f"{fallback_cases}")

    def test_scenario_and_custom_lobs_in_one_peril(self):
        """[BUG-006] A peril mixing scenario LoBs and custom LoBs calibrates every LoB

        Purpose: R loops over the custom LoBs with the number of all LoBs (while LoB_step2
            <= length of the miss factor list), so a peril mixing both kinds reads beyond
            the custom list and fails; Python handles each LoB by name.
        Source: PS6_multiline_main_eframe_Local.R (customs_action), 2-fit_custom.R
            (lob_names_custom[LoB_step2]).
        Expected: 3 scenario LoBs fitted with their chosen law and the custom LoB with its
            table; the peril is complete, without error.
        """
        with tempfile.TemporaryDirectory() as tmp:
            peril_dir = write_peril(Path(tmp) / "inputs" / "peril", custom=BASE_CUSTOM)
            peril = load_peril(peril_dir)
            peril = peril[0] if isinstance(peril, tuple) else peril
            log = IssueLog()
            calibration = calibrate_peril(peril, log)
        laws = {name: type(lob.severity).__name__ for name, lob in calibration.lobs.items()}
        self.check_equal("law used per LoB", laws, {"Cargo": "Custom", "Hull": "Lognormal",
                                                    "Liability": "GeneralizedPareto", "Property": "Weibull"})
        self.check_true("peril complete", calibration.complete)
        self.check_equal("errors", log.errors, [])


class TestBoundedLaws(TraceableTestCase):
    def test_gpd_near_the_smallest_return_period(self):
        """[CAL-010] A GPD ending just above Loss2 is kept, and a law that cannot reach the PML is reported

        Purpose: near the smallest feasible return period the GPD through both points has a
            very negative xi and ends just above Loss2: R shows huge or infinite fitting
            errors for it (the return period of Loss2 computed through the cdf is
            meaningless so close to the end of the support), although the law goes through
            both points. Python must keep it like R, judge it on its OEP losses, and tell
            the user that the law cannot reach the PML (R said nothing; e.g. Liability_
            General of the R test runs is bounded at 23.7 M for a PML of 100 M).
        Source: 2-fit_scenarios_poisson.R / negbin.R (search_xi, error_function); R test
            run multi_lob/Construction; analysis of phase 3.
        Expected: on 360 scenarios with RP1 = 1.02 to 1.25 x the smallest feasible RP,
            every GPD fit is kept and gives OEP losses at RP1 and RP2 within 1e-9 of Loss1
            and Loss2, including the fits whose R error exceeds 1; warning CAL-BOUNDED-LAW
            on Liability_General (bound 23,744,370) and, with "ends at Loss2", on a LoB
            whose GPD ends at Loss2.
        """
        large_r_error = checked = 0
        for frequency in (FrequencyModel(POISSON, 0.025, 0.025), FrequencyModel(NEGATIVE_BINOMIAL, 0.08, 0.2),
                          FrequencyModel(POISSON, 0.08, 0.08)):
            rp_min = minimum_return_period(frequency)
            for k in (1.02, 1.05, 1.1, 1.25):
                for rp_ratio in (2.0, 5.0, 20.0):
                    for loss1 in (1.2e6, 2e6, 5e6, 2e7, 1e8):
                        for loss_ratio in (1.2, 4.0):
                            scenario = Scenario(1e6, k * rp_min, loss1, k * rp_min * rp_ratio, loss1 * loss_ratio,
                                                loss1 * loss_ratio * 5)
                            fit = fit_law(SeverityLaw.GPD, scenario, frequency)
                            checked += 1
                            if not fit.ok:
                                self.check_true(f"{scenario}: GPD kept", False, fit.message)
                                continue
                            large_r_error += not fit.error <= 1.0
                            losses = oep_loss(frequency, fit.severity,
                                              [scenario.return_period_1, scenario.return_period_2])
                            gap = max(abs(losses[0] / scenario.loss_1 - 1), abs(losses[1] / scenario.loss_2 - 1))
                            self.check_true(f"{scenario}: both scenarios reproduced", gap <= 1e-9, f"gap {gap:.2e}")
        self.check_equal("scenarios checked", checked, 360)
        self.check_true("fits with an R error above 1 that do go through both points", large_r_error > 0,
                        f"{large_r_error} fits")

        peril = load_peril(converted_test_cases() / "multi_lob" / "Construction")
        peril = peril[0] if isinstance(peril, tuple) else peril
        log = IssueLog()
        calibrate_peril(peril, log)
        bounded = [issue for issue in log.warnings if issue.code == "CAL-BOUNDED-LAW"]
        self.check_equal("CAL-BOUNDED-LAW in the R test run", [issue.location for issue in bounded],
                         ["Liability_General"])
        self.check_true("bound given", "23,744,370" in bounded[0].message, bounded[0].message)

        with tempfile.TemporaryDirectory() as tmp:
            rp_min = minimum_return_period(thin(FrequencyModel(POISSON, 0.1, 0.1), 0.0))
            peril_dir = write_peril(Path(tmp) / "inputs" / "peril", lobs=modified_lobs(
                Hull={"law": "Generalized Pareto", "rp1": 1.05 * rp_min, "loss1": 5e6, "rp2": 5.25 * rp_min,
                      "loss2": 6e6, "pml": 3e7}))
            peril = load_peril(peril_dir)
            peril = peril[0] if isinstance(peril, tuple) else peril
            log = IssueLog()
            calibration = calibrate_peril(peril, log)
        hull = [issue for issue in log.warnings if issue.code == "CAL-BOUNDED-LAW" and issue.location == "Hull"]
        self.check_true("GPD ending at Loss2 reported", len(hull) == 1 and "ends at Loss2" in hull[0].message,
                        [issue.message for issue in hull])
        self.check_true("peril complete", calibration.complete)

