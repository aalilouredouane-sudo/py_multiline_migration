"""Year-on-year analysis, phase Y5: N-1 folders with known changes, order of the steps."""

import csv
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from multiline.issues import IssueLog
from multiline.simulation import TOTAL
from multiline.yoy import STEPS, YoyError, check_sum, run_yoy
from tests.builders import BASE_CUSTOM, BASE_LOBS, modified_lobs, write_peril, write_run_settings
from tests.evidence import TraceableTestCase
from tests import test_yoy
from tests.test_yoy import INDICATORS, every_group_changed

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import check_yoy_standalone as standalone  # noqa: E402
import study_yoy_sensitivity as sensitivity  # noqa: E402
import generate_previous_year_inputs as generator  # noqa: E402

YEARS = {"simulated_years": 20_000, "catfile_years": 2_000, "plots": "No"}
REVERSE = STEPS[:3] + tuple(reversed(STEPS[3:-1])) + STEPS[-1:]


def write_n_folder(root):
    """N folder of three perils: one of 14 LoBs (12 fitted, 2 custom), one of 3 LoBs, one of 1 LoB."""
    many = {f"{name}_{i}": lob for i in (1, 2, 3, 4) for name, lob in BASE_LOBS.items()}
    custom = {"Cargo": BASE_CUSTOM["Cargo"], "Freight": {"losses": BASE_CUSTOM["Cargo"]["losses"] * 0.5, "mf": 0.2}}
    write_peril(root / "Aviation", lobs=many, custom=custom, parameters={"frequency_mean": 0.3, "frequency_variance": 0.6})
    write_peril(root / "Marine", lobs=modified_lobs(), parameters={"peril": "Marine", "frequency_mean": 0.2,
                                                                   "frequency_variance": 0.2})
    write_peril(root / "Nuclear", lobs={"Hull": BASE_LOBS["Hull"]}, parameters={"peril": "Nuclear"})
    write_run_settings(root, YEARS)
    return root


class TestKnownChanges(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def test_generated_previous_year(self):
        """[YOY-027] N-1 folder with known changes: the analysis finds them, and only them

        Purpose: validation of the whole year-on-year chain on folders where the truth is known:
            tools/generate_previous_year_inputs.py writes, from an N folder, an N-1 folder with
            known changes of every kind and their list; the analysis must find each change at
            its step, and nothing else (docs/yoy.md section 8).
        Source: docs/yoy.md section 8; tools/generate_previous_year_inputs.py.
        Expected: generator on an N folder of 3 perils (14, 3 and 1 LoBs): the peril of 14 LoBs
            gets every kind of change, the peril of 1 LoB none; the N folder is unchanged
            (same bytes); the N-1 folder is valid; both years run (exit code 0) and the check of
            the changes found against known_changes.csv gives no difference (renamed LoB at
            step 9); on every peril, the method effect (0b - 0a) is 0 within 1e-9 relative (the
            published catfile keeps 15 significant digits); an existing or
            nested target folder is refused.
        """
        source = write_n_folder(self.root / "n")
        before = {path: path.read_bytes() for path in source.rglob("*") if path.is_file()}
        target = self.root / "generated"
        manifest = generator.generate(source, target)
        after = {path: path.read_bytes() for path in source.rglob("*") if path.is_file()}
        self.check_true("N folder unchanged", before == after)
        kinds = {row[1] for row in manifest if row[0] == "Aviation"}
        self.check_equal("peril of 14 LoBs: every kind of change", kinds, set(generator.KINDS))
        self.check_true("peril of 1 LoB: no change", not [row for row in manifest if row[0] == "Nuclear"])
        self.check_equal("check against the known changes", generator.run_and_check(target, workers=1), 0)
        with open(target / generator.CHECK, encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        self.check_true("every known change with a step checked", len([r for r in rows if r["step"]])
                        == len([row for row in manifest if row[2]]), f"{len(rows)} rows")
        method = [r for r in rows if r["item"] == "method effect (0b - 0a)"]
        self.check_equal("method effect checked on every peril", len(method), 3)
        self.check_true("method effect 0 (0b = 0a), renamed LoB and amounts in Thousands included",
                        all(r["status"] == "OK" for r in method), "; ".join(r["detail"] for r in method))
        self.check_true("no difference", all(r["status"] == "OK" for r in rows))
        for label, folder in (("existing folder", target), ("folder inside N", source / "sub")):
            with self.assertRaises(SystemExit):
                generator.generate(source, folder)
            self.check_true(f"{label} refused", True)


class TestStandaloneSteps(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def test_steps_as_standalone_runs(self):
        """[YOY-029] Each year-on-year step = a standalone run of the inputs of that step

        Purpose: the figures of a step are those of an ordinary run of its inputs (mix of N-1 and
            N inputs): the step engine (losses reused between steps, calibration cache, inputs
            under the N names and in the unit of N) adds nothing of its own (docs/yoy.md section 8).
        Source: docs/yoy.md sections 4 and 8; tools/check_yoy_standalone.py.
        Expected: on the generated case of YOY-027 (every kind of change on the peril of 14 LoBs,
            renamed LoB and amounts in Thousands included), every computed step written as an input
            folder and run on its own (exit code 0): mean, AEP 200, OEP 200 and STEC of the total and
            of each LoB, total AEP at 10 to 500 years, equal to the step figures within 1e-9
            relative (the catfile file keeps 15 significant digits); on the peril of 14 LoBs, steps
            0b and 1 to 9 all computed and checked.
        """
        target = self.root / "generated"
        generator.generate(write_n_folder(self.root / "n"), target)
        check = self.root / "check"
        self.check_equal("standalone check exit code", standalone.check_standalone(target / "current", check, workers=1), 0)
        rows = pd.read_csv(check / standalone.CHECK, dtype={"step": str})
        self.check_true("every figure equal", (rows["status"] == "OK").all(),
                        f"{(rows['status'] != 'OK').sum()} difference(s)")
        self.check_true("largest relative gap within 1e-9", rows["relative gap"].max() <= standalone.TOLERANCE,
                        f"{rows['relative gap'].max():.1e}")
        steps = set(rows.loc[rows["peril"] == "Aviation", "step"])
        self.check_equal("steps checked on the peril of 14 LoBs", steps,
                         {"0b", "1", "2", "3", "4", "5", "6", "7", "8", "9"})


class TestSensitivityTool(TraceableTestCase):
    def test_sensitivity_study(self):
        """[YOY-030] Sensitivity study: one input scaled, the effect varies as it should

        Purpose: the one-off sensitivity study of the year-on-year analysis
            (tools/study_yoy_sensitivity.py, grand test of 2026-12-23) must itself be right: the
            inputs it scales, the effects it reads and the checks it makes.
        Source: docs/yoy.md section 8; tools/study_yoy_sensitivity.py.
        Expected: on a peril of 3 fitted LoBs and on a peril of 1 custom LoB (20,000 years): every
            kind that applies is run at every factor; factor 1: only step 0b computed, no effect;
            all amounts x factor: every figure of N = N-1 x factor (1e-6); custom table x factor
            on the custom peril: every figure x factor; PML: the change at step 4 only, the mean
            does not decrease with the factor; no check of the study in PROBLEM.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_peril(root / "Fitted", lobs=modified_lobs())
            write_peril(root / "Custom", lobs={}, custom=BASE_CUSTOM, parameters={"peril": "Marine"})
            write_run_settings(root, YEARS)
            log = IssueLog()
            from multiline.inputs import load_perils, read_parameters, read_run_settings
            from multiline.pipeline import find_peril_dirs
            workbook = read_parameters(root, log)
            settings = read_run_settings(root, log, workbook)
            perils = load_perils(root, find_peril_dirs(root), settings, workbook, log)
            years = (20_000, 2_000)
            rows = [row for name in ("Fitted", "Custom") for row in sensitivity.run_peril((name, perils[name][0], years))]
        effects = pd.DataFrame(rows)
        ok = effects[effects["status"] == "ok"]
        fitted = ok[ok["peril"] == "Fitted"]
        self.check_equal("fitted peril: kinds run", set(fitted["kind"]),
                         set(sensitivity.KINDS) - {"custom table"})
        self.check_true("every factor run for the PML", len(fitted[fitted["kind"] == "PML"]) == len(sensitivity.FACTORS))
        one = ok[ok["factor"] == 1.0]
        self.check_true("factor 1: only 0b computed, no effect",
                        (one["steps_computed"] == "0b").all() and (one["steps_with_effect"] == "").all())
        for name, kind in (("Fitted", "all amounts"), ("Custom", "all amounts"), ("Custom", "custom table")):
            part = ok[(ok["peril"] == name) & (ok["kind"] == kind)]
            gaps = [abs(r[f"N {i}"] - r[f"N-1 {i}"] * r["factor"]) / abs(r[f"N-1 {i}"] * r["factor"])
                    for _, r in part.iterrows() for i in ("mean", "aep_200", "stec")]
            self.check_true(f"{name}, {kind}: figures x factor", max(gaps) <= sensitivity.SCALE_TOLERANCE,
                            f"{max(gaps):.1e}")
        pml = fitted[fitted["kind"] == "PML"].sort_values("factor")
        self.check_true("PML: step 4 only", set(pml.loc[pml["factor"] != 1.0, "steps_with_effect"]) == {"4"})
        self.check_true("PML: mean does not decrease", (pml["N mean"].diff().dropna() >= 0).all())
        rps = {"Fitted": [(lob.scenario.return_period_1, lob.scenario.return_period_2)
                          for lob in perils["Fitted"][0].lobs.values()], "Custom": []}
        table = sensitivity.checks(effects, rps)
        self.check_true("no check in PROBLEM", (table["status"] != "PROBLEM").all(),
                        "; ".join(table.loc[table["status"] == "PROBLEM", "problems"]))


class TestStepOrder(TraceableTestCase):
    """Order of the steps: the study order (reverse) against the tool order."""

    # helpers of the step engine tests (the class itself is not imported: its tests would run twice)
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cases = 0

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    write_case, pair = test_yoy.TestStepEngine.write_case, test_yoy.TestStepEngine.pair

    def test_reverse_order(self):
        """[YOY-028] Order of the steps (one-off study): same total, effects moved only by interactions

        Purpose: the order of the steps is a convention (decision of 2026-12-22, frequency before
            severity); the one-off study runs steps 2 to 8 in the reverse order to measure its
            effect (tools/study_yoy_order.py). This checks the study engine.
        Source: docs/yoy.md (order of the steps, order study); multiline/yoy.py run_yoy(order).
        Expected: with every group changed, the reverse order ends on the same figures as the tool
            order (every column and indicator, to the last digit) and its effects add up; with one
            group changed (PML of Hull), the effect is the same in both orders (to the last digit);
            an order that moves 0b, 0c, 1 or 9, or drops a step, is refused.
        """
        previous, current = every_group_changed()
        matched, peril, settings = self.pair(previous, current)
        years = (settings.simulated_years, settings.catfile_years)
        tool = run_yoy(matched, peril, years, years, None, IssueLog())
        reverse = run_yoy(matched, peril, years, years, None, IssueLog(), order=REVERSE)
        self.check_equal("reverse order: step ids", [s.step.id for s in reverse.steps],
                         ["0b", "0c", "1", "8", "7", "6", "5", "4", "3", "2", "9"])
        self.check_true("same N figures", tool.steps[-1].figures == reverse.steps[-1].figures)
        check_sum(reverse)
        self.check_true("effects add up (reverse order)", True)
        differences = [step for step, effect in tool.effects() if effect != dict(reverse.effects())[step]]
        self.check_true("some effects depend on the order (interactions)", differences, differences)

        matched, peril, settings = self.pair(current={"lobs": modified_lobs(Hull={"pml": 3e8})})
        one = [run_yoy(matched, peril, years, years, None, IssueLog(), order=order) for order in (STEPS, REVERSE)]
        for indicator in INDICATORS:
            self.check_equal(f"single change: effect on {indicator}", dict(one[0].effects(TOTAL, indicator))["4"],
                             dict(one[1].effects(TOTAL, indicator))["4"])
        for label, order in (("9 moved", STEPS[:-2] + STEPS[-1:] + STEPS[-2:-1]),
                             ("step dropped", STEPS[:5] + STEPS[6:]),
                             ("1 moved", STEPS[:2] + STEPS[3:4] + STEPS[2:3] + STEPS[4:])):
            with self.assertRaises(YoyError):
                run_yoy(matched, peril, years, years, None, IssueLog(), order=order)
            self.check_true(f"order refused: {label}", True)


class TestParityWithR(TraceableTestCase):
    def test_r_aoc(self):
        """[PAR-007] Year-on-year analysis against the R AoC: same states, same figures within noise

        Purpose: the Python steps reproduce the R analysis of change where both tools compute the
            same inputs: N-1 (Python 0b, R Step0), N (Python 9, R Central), the intermediate states
            where both have switched the same groups of inputs, and the change N - N-1.
        Source: R AoC runs (PS6_multiline_main_eframe_Local.R with AoC_bool = Yes, 0-*.R) on 7 perils
            of an N-1 folder with known changes generated from the R-compatible sample folder
            (tools/compare_yoy_with_r.py --freeze, 200,000 simulated years, 50,000 catfile years);
            frozen extract tests/data/r_reference/yoy (inputs, known changes, R step figures and
            standard errors).
        Expected: Python run_yoy on the frozen inputs (same years); for every compared state and the
            change N - N-1, total mean, AEP 200 and STEC of the catfile: |Python - R| <= 4.5
            standard errors of the gap (each tool has its own random numbers); every peril has the
            states N-1 and N compared.
        """
        import compare_yoy_with_r as parity
        frozen = parity.FROZEN
        self.check_true("frozen R extract present", (frozen / "r_steps.csv").is_file(), str(frozen))
        manifest = pd.read_csv(frozen / "known_changes.csv", dtype=str, keep_default_na=False)
        r_steps = pd.read_csv(frozen / "r_steps.csv")
        perils = sorted(set(r_steps["peril"]))
        with tempfile.TemporaryDirectory() as tmp:
            generated = Path(tmp) / "generated"
            shutil.copytree(frozen / "inputs", generated)
            results = parity.python_steps(generated, perils, (parity.FROZEN_YEARS, 50_000))
        for peril in perils:
            changed = {parity.KIND_GROUP[k] for k in manifest.loc[manifest["peril"] == peril, "kind"]
                       if k in parity.KIND_GROUP}
            rows = parity.compare(peril, changed, results[peril], r_steps[r_steps["peril"] == peril])
            compared = {row["Python step"] for row in rows}
            self.check_true(f"{peril}: N-1 and N compared", {"0b", "9"} <= compared, sorted(compared))
            for row in rows:
                self.check_close(f"{peril} {row['comparison']} {row['figure']}: z", row["z"], 0.0,
                                 abs_tol=parity.Z_BOUND)


if __name__ == "__main__":
    unittest.main()
