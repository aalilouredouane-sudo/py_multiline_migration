"""Year-on-year analysis: the step engine (tool/docs/yoy.md sections 3 to 7)."""

import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from multiline.common.issues import IssueLog
from multiline.downsizing.catfile import build_catfile
from multiline.run.orchestration import run
from multiline.severity.fitting import calibrate_peril
from multiline.simulation.losses import TOTAL, simulate_peril
from multiline.yoy.previous_year import MAPPING_FILE, load_previous_year
from multiline.yoy.steps import (CORRELATION, CalibrationCache, FREQUENCY, INDICATORS, LAW, MISS_FACTOR, PML, SCENARIOS,
                                 STEPS, THRESHOLD, check_sum, read_catfile, run_yoy, step_figures)
from tests.builders import BASE_CUSTOM, BASE_LOBS, default_correlation, modified_lobs, write_peril, write_run_settings
from tests.evidence import TraceableTestCase
from tests.test_yoy_inputs import load_folder, write_previous_peril

YEARS = {"simulated_years": 20_000, "catfile_years": 2_000, "plots": "No"}
STEP_GROUP = {"1": "perimeter", "2": FREQUENCY, "3": MISS_FACTOR, "4": PML, "5": THRESHOLD, "6": SCENARIOS,
              "7": LAW, "8": CORRELATION, "9": "perimeter"}


def differences(a, b):
    """Groups of inputs that differ between two PerilInputs."""
    found = set()
    if (a.parameters.frequency_mean, a.parameters.frequency_variance) != \
            (b.parameters.frequency_mean, b.parameters.frequency_variance):
        found.add(FREQUENCY)
    if list(a.lobs) != list(b.lobs):
        found.add("perimeter")
    common = sorted(set(a.lobs) & set(b.lobs))
    for name in common:
        x, y = a.lobs[name], b.lobs[name]
        if x.miss_factor != y.miss_factor:
            found.add(MISS_FACTOR)
        if x.is_custom != y.is_custom or x.severity_law != y.severity_law:
            found.add(LAW)
        elif x.is_custom:
            if not np.array_equal(x.custom_losses, y.custom_losses):
                found.add(SCENARIOS)
        else:
            s, t = x.scenario, y.scenario
            if s.pml != t.pml:
                found.add(PML)
            if s.threshold != t.threshold:
                found.add(THRESHOLD)
            if (s.return_period_1, s.loss_1, s.return_period_2, s.loss_2) != \
                    (t.return_period_1, t.loss_1, t.return_period_2, t.loss_2):
                found.add(SCENARIOS)
    if not a.correlation.loc[common, common].equals(b.correlation.loc[common, common]):
        found.add(CORRELATION)
    return found


def correlation_with(names, pairs, rho=0.5):
    """Correlation dict: rho between all LoBs, except the given {(a, b): value}."""
    matrix = default_correlation(names, rho)
    for (a, b), value in pairs.items():
        matrix[a][b] = matrix[b][a] = value
    return matrix


def every_group_changed():
    """(N-1 peril, N peril) keyword arguments of write_peril: every group of inputs changes, every
    intermediate mix valid."""
    previous = {"custom": BASE_CUSTOM}
    lobs = modified_lobs(Hull={"mf": 0.1, "pml": 3e8, "threshold": 1.5e6, "loss1": 6e6},
                         Liability={"law": "Lognormale"})
    lobs.pop("Property")
    lobs["Marine"] = dict(BASE_LOBS["Property"])
    custom = {"Cargo": {"losses": BASE_CUSTOM["Cargo"]["losses"] * 1.2, "mf": 0.1}}
    names = ["Cargo", "Hull", "Liability", "Marine"]
    current = {"lobs": lobs, "custom": custom, "parameters": {"frequency_mean": 0.12, "frequency_variance": 0.15},
               "correlation": correlation_with(names, {("Hull", "Liability"): 0.3})}
    return previous, current


class TestStepEngine(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cases = 0

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def write_case(self, previous=None, current=None, years=None):
        """N and N-1 input folders of a case; returns the N input folder."""
        self.cases += 1
        folder = self.root / f"case_{self.cases}"
        write_peril(folder / "n" / "Aviation", **(current or {}))
        write_run_settings(folder / "n", {**YEARS, **(years or {}), "previous_year_inputs": "../n_1"})
        write_previous_peril(folder / "n_1" / "Aviation", **(previous or {}))
        write_run_settings(folder / "n_1", YEARS)
        return folder / "n"

    def pair(self, previous=None, current=None, years=None):
        """(PreviousYearPeril, N PerilInputs, N settings) of a case."""
        inputs = self.write_case(previous, current, years)
        settings, perils = load_folder(inputs)
        self.check_equal("N inputs valid", [i.describe() for i in perils["Aviation"][1].errors], [])
        previous_year = load_previous_year(settings, perils, inputs)
        self.check_true("previous year matched", "Aviation" in previous_year.perils,
                        "; ".join(i.describe() for log in previous_year.logs.values() for i in log.issues))
        return previous_year.perils["Aviation"], perils["Aviation"][0], settings

    def yoy(self, previous=None, current=None, years=None, n_run=False):
        """(YoyResult, IssueLog) of a case; n_run: step 9 taken from a run of N (as the run)."""
        matched, peril, settings = self.pair(previous, current, years)
        log = IssueLog()
        result = catfile = None
        if n_run:
            result, catfile = n_run_of(peril, settings)
        yoy = run_yoy(matched, peril, (matched.simulated_years, matched.catfile_years),
                      (settings.simulated_years, settings.catfile_years), catfile, log)
        return yoy, log

    def check_zero_effects(self, yoy, label, except_steps=()):
        for before, after in zip(yoy.steps, yoy.steps[1:]):
            if after.step.id in except_steps:
                continue
            self.check_true(f"{label}: step {after.step.id} not computed", not after.computed)
            same = all(after.value(column, indicator) - before.value(column, indicator) == 0.0
                       for column in after.figures for indicator in INDICATORS)
            self.check_true(f"{label}: step {after.step.id} effect exactly 0", same)

    def test_step_inputs(self):
        """[YOY-009] Each step switches its group of inputs only

        Purpose: the effect of a step must be the effect of its inputs and of nothing else.
        Source: tool/docs/yoy.md section 3 (steps and their order, decision of 2026-12-22).
        Expected: on a peril where every group changes (deleted and new LoB, frequency, miss
            factor, PML, threshold, scenarios, custom table, law, correlation), the inputs of
            each step differ from those of the previous step in its own group only; step 0b has
            the N-1 inputs, step 9 the N inputs; every step is computed.
        """
        previous, current = every_group_changed()
        yoy, log = self.yoy(previous, current)
        matched, peril, _ = self.pair(previous, current)
        self.check_true("0b = N-1 inputs", differences(yoy.step("0b").inputs, matched.peril) == set())
        self.check_true("9 = N inputs", differences(yoy.step("9").inputs, peril) == set())
        for before, after in zip(yoy.steps[1:], yoy.steps[2:]):
            expected = {STEP_GROUP[after.step.id]}
            self.check_equal(f"step {after.step.id} {after.step.name}: groups switched",
                             differences(before.inputs, after.inputs), expected)
            self.check_true(f"step {after.step.id} computed", after.computed)
        self.check_equal("step 6: custom table and scenarios", sorted(c.lob for c in yoy.step("6").changes),
                         ["Cargo", "Hull"])
        self.check_equal("no issue", [i.describe() for i in log.issues], [])

    def test_custom_and_fitted_switch(self):
        """[YOY-010] Custom <-> fitted LoB switches at step 7, new custom table at step 6

        Purpose: a LoB whose severity changes of kind has no PML / threshold / scenario steps:
            it keeps its N-1 severity until step 7 and takes its whole N severity there.
        Source: tool/docs/yoy.md section 3 (custom <-> fitted, decision of 2026-12-22).
        Expected: Hull (fitted -> custom) and Cargo (custom -> fitted) keep their N-1 severity up
            to step 6 and take their N severity at step 7 only; Freight (custom -> custom) takes
            its new table at step 6; the N miss factor of Hull comes at step 3.
        """
        cargo_fitted = dict(BASE_LOBS["Liability"])
        previous = {"lobs": {"Hull": BASE_LOBS["Hull"], "Liability": BASE_LOBS["Liability"]},
                    "custom": {"Cargo": BASE_CUSTOM["Cargo"], "Freight": {"losses": np.linspace(1e5, 2e7, 11), "mf": 0.2}}}
        current = {"lobs": {"Cargo": cargo_fitted, "Liability": BASE_LOBS["Liability"]},
                   "custom": {"Hull": {"losses": np.linspace(1e6, 1e8, 11), "mf": 0.05},
                              "Freight": {"losses": np.linspace(1e5, 3e7, 11), "mf": 0.2}}}
        yoy, _ = self.yoy(previous, current)
        matched, peril, _ = self.pair(previous, current)
        for step in yoy.steps:
            hull, cargo = step.inputs.lobs["Hull"], step.inputs.lobs["Cargo"]
            n_severity = step.step.id in ("7", "8", "9")
            self.check_equal(f"step {step.step.id}: Hull custom", hull.is_custom, n_severity)
            self.check_equal(f"step {step.step.id}: Cargo custom", cargo.is_custom, not n_severity)
            freight = step.inputs.lobs["Freight"].custom_losses
            expected = (peril if step.step.id in ("6", "7", "8", "9") else matched.peril).lobs["Freight"].custom_losses
            self.check_true(f"step {step.step.id}: Freight table", np.array_equal(freight, expected))
        self.check_equal("Hull miss factor at step 3", yoy.step("3").inputs.lobs["Hull"].miss_factor, 0.05)
        self.check_equal("step 7 changes", sorted((c.lob, c.previous, c.current) for c in yoy.step("7").changes),
                         [("Cargo", "Custom", "Generalized Pareto"), ("Hull", "Lognormal", "Custom")])
        self.check_equal("steps 4 and 5 not computed", (yoy.step("4").computed, yoy.step("5").computed),
                         (False, False))

    def test_invalid_intermediate_inputs(self):
        """[YOY-011] Invalid intermediate inputs: the switch is deferred to the next step and reported

        Purpose: a mix of N-1 and N inputs can break a rule that both years meet; the switch is
            then made together with the inputs of the next step, never silently dropped.
        Source: tool/docs/yoy.md section 5 (decision of 2026-12-23).
        Expected: N PML below the N-1 loss at RP2 -> PML deferred from step 4 (and 5) to step 6,
            switched with the scenarios; N frequency making the N-1 RP1 unreachable -> frequency
            deferred from step 2 to step 6 for the whole peril; YOY-DEFERRED warnings; the
            inputs of step 9 are those of N.
        """
        lobs = modified_lobs(Hull={"loss1": 3e6, "loss2": 1e7, "pml": 1.5e7})
        yoy, log = self.yoy(current={"lobs": lobs})
        pml = [(step.step.id, change.note) for step in yoy.steps for change in step.changes if PML in change.item]
        self.check_equal("PML deferred, then switched at step 6", pml,
                         [("4", "deferred to the next step (PML (Limit) must be at least the loss at RP2)"),
                          ("5", "deferred to the next step (PML (Limit) must be at least the loss at RP2)"),
                          ("6", "deferred from an earlier step")])
        self.check_equal("steps 4 and 5 not computed", (yoy.step("4").computed, yoy.step("5").computed),
                         (False, False))
        self.check_equal("step 6 inputs: Hull of N", yoy.step("6").inputs.lobs["Hull"].scenario.pml, 1.5e7)
        self.check_equal("warnings", log.codes("WARNING"), {"YOY-DEFERRED"})

        hull = {"Hull": BASE_LOBS["Hull"]}
        frequency = {"frequency_mean": 0.03, "frequency_variance": 0.03}
        yoy, log = self.yoy(previous={"lobs": hull},
                            current={"lobs": {"Hull": {**BASE_LOBS["Hull"], "rp1": 50, "rp2": 300}},
                                     "parameters": frequency})
        switched = [step.step.id for step in yoy.steps for change in step.changes
                    if change.item == FREQUENCY and change.current is not None]
        self.check_equal("frequency switched at step 6", switched, ["6"])
        self.check_true("frequency deferred at step 2", any(c.note.startswith("deferred to")
                                                            for c in yoy.step("2").changes))
        self.check_equal("step 2 not computed", yoy.step("2").computed, False)
        self.check_equal("step 6 frequency", yoy.step("6").inputs.parameters.frequency_mean, 0.03)
        self.check_true("YOY-DEFERRED", "YOY-DEFERRED" in log.codes("WARNING"))

    def test_unchanged_steps(self):
        """[YOY-012] A step without change is not computed and has an effect of exactly 0

        Purpose: optimisation (decision of 2026-12-22) and exactness: an unchanged step must
            show no effect at all, not a Monte Carlo noise.
        Source: tool/docs/yoy.md sections 5 and 7.
        Expected: N = N-1 except one miss factor -> only step 3 computed (besides 0b), every
            other effect exactly 0 for every column and indicator; N = N-1 -> no step computed.
        """
        yoy, _ = self.yoy(current={"lobs": modified_lobs(Hull={"mf": 0.2})})
        self.check_zero_effects(yoy, "one miss factor", except_steps=("3",))
        self.check_true("step 3 computed", yoy.step("3").computed)
        self.check_true("step 3 effect", dict(yoy.effects(TOTAL, "mean"))["3"] != 0.0)
        yoy, _ = self.yoy()
        self.check_zero_effects(yoy, "same inputs")

    def test_calibration_cache(self):
        """[YOY-013] Only the changed LoBs are recalibrated and resimulated

        Purpose: optimisation (decision of 2026-12-22): a step recalibrates and resimulates the
            LoBs it changes only (frequency and correlation steps change every LoB), and the
            copied losses are exactly those of a full recomputation.
        Source: tool/docs/yoy.md section 5 (optimisation); multiline/simulation/losses.py simulate_peril(reuse=).
        Expected: recalibrated / resimulated LoBs per step as listed; step 9 neither (N run);
            each step recomputed in full gives the same figures, to the last digit.
        """
        previous, current = every_group_changed()
        matched, peril, settings = self.pair(previous, current)
        result, catfile = n_run_of(peril, settings)
        yoy = run_yoy(matched, peril, (matched.simulated_years, matched.catfile_years),
                      (settings.simulated_years, settings.catfile_years), catfile, IssueLog())
        expected = {
            "0b": (["Cargo", "Hull", "Liability", "Property"], ["Cargo", "Hull", "Liability", "Property"]),
            "1": ([], ["Cargo", "Hull", "Liability"]),
            "2": (["Cargo", "Hull", "Liability"], ["Cargo", "Hull", "Liability"]),
            "3": (["Hull"], ["Hull"]), "4": (["Hull"], ["Hull"]), "5": (["Hull"], ["Hull"]),
            "6": (["Cargo", "Hull"], ["Cargo", "Hull"]), "7": (["Liability"], ["Liability"]),
            "8": ([], ["Cargo", "Hull", "Liability"]), "9": ([], []),
        }
        for step in yoy.steps:
            if step.step.id in expected:
                self.check_equal(f"step {step.step.id}: recalibrated, resimulated",
                                 (sorted(step.recalibrated), sorted(step.resimulated)), expected[step.step.id])
        for step in yoy.steps[1:-1]:
            if not step.computed:
                continue
            full = simulate_peril(step.inputs, CalibrationCache().peril(step.inputs), step.simulated_years,
                                  seed=_seed(peril))
            figures, _, _ = step_figures(build_catfile(full, step.catfile_years, 1, 2 ** 62,
                                                       step.inputs.catfile_lob_names))
            self.check_true(f"step {step.step.id}: same as a full recomputation", figures == step.figures)

    def test_one_change_at_a_time(self):
        """[YOY-014] One input changed at a time: its effect appears at its step only

        Purpose: the steps must attribute each change to the right input.
        Source: tool/docs/yoy.md section 3.
        Expected: for each group (deleted LoB, frequency, miss factor, PML, threshold, scenarios,
            custom table, law, correlation, new LoB), a case where only this group changes: its
            step is the only one computed, with an effect on the mean of the total; every other
            effect is exactly 0.
        """
        names = ["Cargo", "Hull", "Liability", "Property"]
        base = {"custom": BASE_CUSTOM}
        cases = {
            "1": {"lobs": {k: v for k, v in BASE_LOBS.items() if k != "Property"}},
            "2": {"parameters": {"frequency_mean": 0.11, "frequency_variance": 0.11}},
            "3": {"lobs": modified_lobs(Liability={"mf": 0.3})},
            "4": {"lobs": modified_lobs(Hull={"pml": 1e8})},
            "5": {"lobs": modified_lobs(Property={"threshold": 1.5e6})},
            "6": {"lobs": modified_lobs(Liability={"loss2": 3e7})},
            "6 (custom table)": {"custom": {"Cargo": {"losses": BASE_CUSTOM["Cargo"]["losses"] * 1.1, "mf": 0.1}}},
            "7": {"lobs": modified_lobs(Property={"law": "Lognormale"})},
            "8": {"correlation": correlation_with(names, {("Hull", "Property"): 0.9})},
            "9": {"lobs": {**BASE_LOBS, "Marine": BASE_LOBS["Hull"]}},
        }
        for case, change in cases.items():
            step = case.split()[0]
            yoy, _ = self.yoy(base, {**base, **change})
            self.check_zero_effects(yoy, f"case {case}", except_steps=(step,))
            effect = dict(yoy.effects(TOTAL, "mean"))[step]
            self.check_true(f"case {case}: effect at step {step}", effect != 0.0, f"effect {effect}")

    def test_smooth_effects(self):
        """[YOY-015] Common random numbers: the effect of a small change is smooth

        Purpose: with common random numbers a small change of input gives a small, regular
            effect, not Monte Carlo noise (tool/docs/yoy.md section 5).
        Source: multiline/simulation/random_streams.py RandomStreams (counts by inversion, fixed addresses).
        Expected: custom LoBs only (their severity does not depend on the frequency; a fitted
            LoB is refitted on its scenarios, which offsets most of a frequency change):
            frequency +2 %, +4 %, +6 %, +8 %: the effect of step 2 on the mean and the AEP 200 of
            the total increases with the change (mean: within a factor 1.5 of proportional);
            miss factor of Freight 0.3 -> 0.32 / 0.34 / 0.36: the mean and the AEP 200 of the total
            decrease at each step (fewer hits, same random numbers: every simulated year loses or
            keeps its losses, so every order statistic kept in the catfile decreases). The
            figures of one LoB in the catfile also carry the noise of the downsizing, stratified
            on the total (tool/docs/limitations.md): they are not required to be monotone.
        """
        custom = {"Cargo": BASE_CUSTOM["Cargo"], "Freight": {"losses": np.linspace(1e5, 3e7, 11), "mf": 0.3}}
        effects = {}
        for change in (0.002, 0.004, 0.006, 0.008):
            frequency = {"frequency_mean": 0.1 + change, "frequency_variance": 0.1 + change}
            yoy, _ = self.yoy(previous={"lobs": {}, "custom": custom},
                              current={"lobs": {}, "custom": custom, "parameters": frequency})
            effects[change] = {indicator: dict(yoy.effects(TOTAL, indicator))["2"] for indicator in INDICATORS}
        for indicator in ("mean", "aep_200"):
            values = [effects[change][indicator] for change in sorted(effects)]
            self.check_true(f"frequency: {indicator} effect increasing", all(b >= a for a, b in zip(values, values[1:]))
                            and values[0] > 0, str(values))
        per_unit = [effects[change]["mean"] / change for change in sorted(effects)]
        self.check_true("frequency: mean effect about proportional", max(per_unit) / min(per_unit) < 1.5, str(per_unit))
        for indicator in ("mean", "aep_200"):
            values = []
            for miss in (0.32, 0.34, 0.36):
                changed = {**custom, "Freight": {**custom["Freight"], "mf": miss}}
                yoy, _ = self.yoy(previous={"lobs": {}, "custom": custom}, current={"lobs": {}, "custom": changed})
                values.append(yoy.step("3").value(TOTAL, indicator))
            values.insert(0, yoy.step("0b").value(TOTAL, indicator))
            self.check_true(f"miss factor: total {indicator} decreasing", all(b <= a for a, b in zip(values, values[1:]))
                            and values[-1] < values[0], str(values))

    def test_step_9_is_the_n_run(self):
        """[YOY-016] Step 9 = the N run, to the last digit

        Purpose: the analysis must end exactly on the published N figures.
        Source: tool/docs/yoy.md section 7 (automatic checks).
        Expected: step 9 computed by the engine = the figures of a run of N (calibrate_peril,
            simulate_peril, build_catfile as the run), every column and indicator; with the
            N run given and no new LoB, step 8 = N exactly (no YOY-CHECK warning).
        """
        previous, current = every_group_changed()
        matched, peril, settings = self.pair(previous, current)
        yoy = run_yoy(matched, peril, (matched.simulated_years, matched.catfile_years),
                      (settings.simulated_years, settings.catfile_years), log=IssueLog())
        _, catfile = n_run_of(peril, settings)
        self.check_true("step 9 computed = N run", yoy.step("9").figures == step_figures(catfile)[0])

        current = {**current, "lobs": {k: v for k, v in current["lobs"].items() if k != "Marine"},
                   "correlation": correlation_with(["Cargo", "Hull", "Liability"], {("Hull", "Liability"): 0.3})}
        yoy, log = self.yoy(previous, current, n_run=True)
        self.check_true("step 9 not computed", not yoy.step("9").computed)
        self.check_true("step 8 = N run", yoy.step("8").figures == yoy.step("9").figures)
        self.check_equal("no YOY-CHECK", log.codes(), set())

    def test_effects_add_up(self):
        """[YOY-017] N-1 recomputed + sum of the effects = N

        Purpose: the waterfall must close on the published N: nothing unexplained between N-1
            recomputed and N. The effects are differences of consecutive steps, so the sum closes
            by construction up to rounding (checked at run time by check_sum); what matters is
            that the last step is the N run itself.
        Source: tool/docs/yoy.md section 7 (automatic checks).
        Expected: one result per step of STEPS, in order; for every column and indicator, 0b +
            sum of the effects = step 9 (relative 1e-9) = the figures of the N run.
        """
        previous, current = every_group_changed()
        matched, peril, settings = self.pair(previous, current)
        result, catfile = n_run_of(peril, settings)
        yoy = run_yoy(matched, peril, (matched.simulated_years, matched.catfile_years),
                      (settings.simulated_years, settings.catfile_years), catfile, IssueLog())
        n_figures = step_figures(catfile)[0]
        for column in yoy.step("9").figures:
            for indicator in INDICATORS:
                total = yoy.step("0b").value(column, indicator) + sum(e for _, e in yoy.effects(column, indicator))
                self.check_close(f"{column} {indicator}", total, n_figures[column][indicator],
                                 rel_tol=1e-9, abs_tol=1e-6)
        self.check_equal("steps", [step.step.id for step in yoy.steps], [step.id for step in STEPS])
        check_sum(yoy)   # raises YoyError if not

    def test_n_outputs_unchanged(self):
        """[YOY-025] Run with year-on-year analysis: the N outputs are identical to the run without

        Purpose: decision of 2026-12-22: a run with or without year-on-year analysis gives the
            same N; the steps run after the N outputs and never change them.
        Source: tool/docs/yoy.md section 5; multiline/run/peril.py (year_on_year after simulate_and_write).
        Expected: same catfile (bytes) and same STEC file with and without previous year folder;
            exit code 0; the step table in run.log, ending on the N STEC.
        """
        previous, current = every_group_changed()
        inputs = self.write_case(previous, current)
        with_yoy = self.root / "with_yoy"
        with self.assertLogs("multiline", level="INFO") as logs:
            self.check_equal("exit code with year-on-year", run(inputs, output_dir=with_yoy, workers=1), 0)
        write_run_settings(inputs, {"previous_year_inputs": ""})
        without = self.root / "without_yoy"
        self.check_equal("exit code without", run(inputs, output_dir=without, workers=1), 0)
        for relative in ("catfile", "backtests/stec.csv"):
            files = [sorted((folder / "Aviation").glob(relative + ("/*.csv" if relative == "catfile" else "")))
                     for folder in (with_yoy, without)]
            self.check_true(f"{relative}: same bytes", files[0] and all(a.read_bytes() == b.read_bytes()
                                                                        for a, b in zip(*files)))
        lines = [line for line in logs.output if "9  New LoBs" in line]
        self.check_true("step table in run.log", len(lines) == 1, "\n".join(logs.output[-30:]))


class TestPublishedFigures(TraceableTestCase):
    """Step 0a: the published figures of the previous year, from its catfile."""

    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def previous_run(self, years=None, **peril):
        """Run of the previous year (inputs_2026 -> out_2026); returns the run folder."""
        write_previous_peril(self.root / "inputs_2026" / "Aviation", **peril)
        write_run_settings(self.root / "inputs_2026", {**YEARS, **(years or {})})
        output = self.root / "out_2026"
        self.check_equal("previous year run: exit code", run(self.root / "inputs_2026", output_dir=output, workers=1), 0)
        return output

    def current(self, previous_inputs, previous_outputs=None, years=None, **peril):
        """(PreviousYearInputs, N peril, N settings) of the N folder inputs_2027."""
        write_peril(self.root / "inputs_2027" / "Aviation", **peril)
        write_run_settings(self.root / "inputs_2027", {**YEARS, **(years or {}),
                                                       "previous_year_inputs": str(previous_inputs),
                                                       "previous_year_outputs": str(previous_outputs or "")})
        settings, perils = load_folder(self.root / "inputs_2027")
        return load_previous_year(settings, perils, self.root / "inputs_2027"), perils["Aviation"][0], settings

    def yoy(self, previous_year, peril, settings):
        matched = previous_year.perils["Aviation"]
        log = IssueLog()
        _, catfile = n_run_of(peril, settings)
        return run_yoy(matched, peril, (matched.simulated_years, matched.catfile_years),
                       (settings.simulated_years, settings.catfile_years), catfile, log), log

    def test_published_from_python_outputs(self):
        """[YOY-018] Step 0a: published figures read from the outputs of the previous year run

        Purpose: the year-on-year analysis starts from the figures published last year, read in
            the catfile of the previous year run (decision of 2026-12-23).
        Source: tool/docs/yoy.md section 4 (published N-1 figures); output layout of the tool.
        Expected: previous year folder = the inputs_snapshot of the previous run -> its catfile
            and stec.csv found without the output folder cell; the 0a figures (amounts in
            Thousands converted to Units, Property renamed Property_2027) equal its stec.csv
            x 1,000 (relative 1e-12) for the total and every LoB; the same with the input folder
            and the output folder given in the Run sheet; step 0a in run.log.
        """
        thousands = {name: {**lob, **{k: lob[k] / 1e3 for k in ("threshold", "loss1", "loss2", "pml")}}
                     for name, lob in BASE_LOBS.items()}
        output = self.previous_run(lobs=thousands, parameters={"amount_unit": "Thousands"})
        renamed = {("Property_2027" if name == "Property" else name): lob for name, lob in BASE_LOBS.items()}
        for case, (inputs, outputs) in {"snapshot": (output / "inputs_snapshot", None),
                                        "two cells": (self.root / "inputs_2026", output)}.items():
            previous_year, peril, settings = self.current(inputs, outputs, lobs=renamed,
                                                          raw_files={MAPPING_FILE: "LoB_previous_year;LoB\n"
                                                                                   "Property;Property_2027\n"})
            matched = previous_year.perils["Aviation"]
            self.check_equal(f"{case}: catfile found", matched.published.parent, output / "Aviation" / "catfile")
            self.check_equal(f"{case}: report found", matched.published_report,
                             output / "Aviation" / "backtests" / "stec.csv")
            yoy, log = self.yoy(previous_year, peril, settings)
            self.check_equal(f"{case}: first step", yoy.steps[0].step.id, "0a")
            report = pd.read_csv(output / "Aviation" / "backtests" / "stec.csv").set_index("column")
            for column, row in report.iterrows():
                name = "Property_2027" if column == "Property" else column
                for indicator in ("mean", "aep_200", "stec"):
                    self.check_close(f"{case}: {name} {indicator}", yoy.step("0a").value(name, indicator),
                                     row[f"catfile_{indicator}"] * 1e3, rel_tol=1e-12)
            self.check_equal(f"{case}: no warning", log.codes(), set())

        with self.assertLogs("multiline", level="INFO") as logs:
            run(self.root / "inputs_2027", output_dir=self.root / "out_2027", workers=1)
        self.check_true("step 0a in run.log", any("0a N-1 published" in line for line in logs.output))

    def test_published_catfile_elsewhere(self):
        """[YOY-019] Step 0a from a catfile outside the layout of the tool; report against catfile

        Purpose: the published catfile may come from elsewhere (e.g. the last run of the R tool,
            whose catfile name has one more part); it is found by its content, without any code
            specific to another tool. When the report of the previous year differs from its
            catfile, the catfile is used with a warning (decision of 2026-12-23).
        Source: tool/docs/yoy.md section 4; ReMetrica catfile header Model_ID, Year, EventID, LoBs.
        Expected: a catfile named <year>_<entity>_SA_<peril>_XX_<currency>_<zone>.csv with the
            LoB columns of the previous year -> found, no report check, figures equal to the
            original catfile; two such catfiles -> YOY-PUBLISHED (several), no 0a; none ->
            YOY-PUBLISHED (not found), no 0a, steps from 0b; stec.csv changed -> YOY-PUBLISHED
            (differs), 0a from the catfile.
        """
        output = self.previous_run()
        original = next((output / "Aviation" / "catfile").glob("*.csv"))
        parts = original.name.split("_")
        elsewhere = self.root / "published"
        elsewhere.mkdir()
        shutil.copy(original, elsewhere / "_".join(parts[:2] + ["SA"] + parts[2:]))
        previous_year, peril, settings = self.current(output / "inputs_snapshot", elsewhere)
        matched = previous_year.perils["Aviation"]
        self.check_equal("found by content", matched.published.name, "_".join(parts[:2] + ["SA"] + parts[2:]))
        self.check_equal("no report", matched.published_report, None)
        yoy, log = self.yoy(previous_year, peril, settings)
        reference = step_figures(read_catfile(original, matched.catfile_years))[0]
        self.check_true("figures of the catfile", yoy.step("0a").figures == reference)

        shutil.copy(original, elsewhere / ("copy_" + original.name))
        previous_year, peril, settings = self.current(output / "inputs_snapshot", elsewhere)
        self.check_true("several: warning", any("several catfiles" in i.message
                                                for i in previous_year.logs["Aviation"].warnings))
        self.check_equal("several: no 0a", previous_year.perils["Aviation"].published, None)

        empty = self.root / "empty"
        empty.mkdir()
        (empty / "other.csv").write_text("a,b\n1,2\n", encoding="utf-8")
        previous_year, peril, settings = self.current(output / "inputs_snapshot", empty)
        self.check_true("not found: warning", any("no catfile" in i.message
                                                  for i in previous_year.logs["Aviation"].warnings))
        yoy, _ = self.yoy(previous_year, peril, settings)
        self.check_equal("not found: steps from 0b", yoy.steps[0].step.id, "0b")

        changed = self.root / "out_2026_changed"
        shutil.copytree(output, changed)
        report = changed / "Aviation" / "backtests" / "stec.csv"
        table = pd.read_csv(report)
        table.loc[table["column"] == TOTAL, "catfile_stec"] *= 1.01
        table.to_csv(report, index=False)
        previous_year, peril, settings = self.current(changed / "inputs_snapshot")
        yoy, log = self.yoy(previous_year, peril, settings)
        self.check_true("report differs: warning", any("differs from its catfile" in i.message for i in log.warnings),
                        "; ".join(i.describe() for i in log.issues))
        self.check_true("report differs: catfile used", yoy.step("0a").figures == reference)

    def test_method_effect(self):
        """[YOY-020] Method effect: 0 for an unchanged N-1 of the tool; run settings step when they differ

        Purpose: step 0b isolates the model effects (decision of 2026-12-23): the previous year
            recomputed by the same tool with its own run settings gives its published figures.
        Source: tool/docs/yoy.md section 5 (method effect); fixed-address random numbers.
        Expected: same peril in both years, same settings: 0b = 0a up to the 15 significant
            digits of the catfile file (relative 1e-12), every column and indicator; no step
            computed after 0b; step 9 (N run) = 0b exactly. Previous year run with 10,000
            simulated years, N with 20,000: 0b computed with 10,000 years, step 0c computed with
            the change of settings listed.
        """
        output = self.previous_run()
        previous_year, peril, settings = self.current(output / "inputs_snapshot")
        yoy, log = self.yoy(previous_year, peril, settings)
        for column in yoy.step("0b").figures:
            for indicator in INDICATORS:
                self.check_close(f"0b = 0a: {column} {indicator}", yoy.step("0b").value(column, indicator),
                                 yoy.step("0a").value(column, indicator), rel_tol=1e-12)
        self.check_equal("computed steps", [s.step.id for s in yoy.steps if s.computed], ["0b"])
        self.check_true("step 9 = 0b", yoy.step("9").figures == yoy.step("0b").figures)
        self.check_equal("no warning", log.codes(), set())

        shutil.rmtree(self.root / "out_2026")
        output = self.previous_run(years={"simulated_years": 10_000, "catfile_years": 2_000})
        previous_year, peril, settings = self.current(output / "inputs_snapshot")
        yoy, _ = self.yoy(previous_year, peril, settings)
        self.check_equal("0b with the N-1 settings", (yoy.step("0b").simulated_years, yoy.step("0b").catfile_years),
                         (10_000, 2_000))
        self.check_true("0c computed", yoy.step("0c").computed)
        self.check_equal("0c change", [(c.item, c.previous, c.current) for c in yoy.step("0c").changes],
                         [("run settings", (10_000, 2_000), (20_000, 2_000))])


def _seed(peril):
    from multiline.simulation.random_streams import peril_seed
    return peril_seed(peril.parameters)


def n_run_of(peril, settings):
    """(SimulationResult, Catfile) of the N run, as the run computes them."""
    calibration = calibrate_peril(peril, IssueLog())
    result = simulate_peril(peril, calibration, settings.simulated_years)
    parameters = peril.parameters
    catfile = build_catfile(result, settings.catfile_years, parameters.first_event_id, parameters.last_event_id,
                            peril.catfile_lob_names)
    return result, catfile


if __name__ == "__main__":
    unittest.main()
