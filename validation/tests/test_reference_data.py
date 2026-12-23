"""Integrity of the frozen R reference extracts used by the parity tests."""

import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from tests.evidence import TraceableTestCase

DATA_DIR = Path(__file__).resolve().parent / "data"
INPUTS_DIR = DATA_DIR / "inputs"
REFERENCE_DIR = DATA_DIR / "r_reference"

EXTRACT_FILES = (
    "frequency.csv",
    "lob_frequency.csv",
    "scenario_backtest.csv",
    "correlation_backtest.csv",
    "downsizing_backtest.csv",
    "aep_oep.csv",
    "catfile_summary.csv",
)
# Severity models whose two-point scenario fit has a closed form in R.
CLOSED_FORM_MODELS = ("lnorm", "Weibull", "GPareto")


def input_perils():
    """(case, peril) pairs of the generated test inputs."""
    return sorted(
        (case_dir.name, peril_dir.name)
        for case_dir in INPUTS_DIR.iterdir()
        if case_dir.is_dir()
        for peril_dir in case_dir.iterdir()
        if peril_dir.is_dir()
    )


class TestReferenceExtracts(TraceableTestCase):
    def test_every_input_peril_has_a_complete_reference(self):
        """[REF-001] Every test input peril has a complete frozen R reference

        Purpose: parity tests must cover every generated test case; a missing reference
            would silently reduce the coverage.
        Source: tests/data/inputs (generate_test_inputs.py) and tests/data/r_reference
            (validation/parity/run_r_reference.py + validation/parity/extract_r_reference.py, R tool PS6 multiline).
        Expected: for each (case, peril) of the inputs, the reference folder holds the 7
            common extract files, plus severity_fits.csv.
        """
        perils = input_perils()
        self.check_true("number of input perils > 0", len(perils) > 0, f"{len(perils)} perils")
        for case, peril in perils:
            reference = REFERENCE_DIR / case / peril
            missing = [name for name in (*EXTRACT_FILES, "severity_fits.csv") if not (reference / name).is_file()]
            self.check_equal(f"{case}/{peril}: missing extract files", missing, [])

    def test_r_closed_form_fits_are_exact(self):
        """[REF-002] R reproduces feasible scenarios exactly with closed-form severities

        Purpose: establish the R baseline the Python fits are compared to: for Lognormal,
            Weibull and GPD, R passes exactly through both scenario points of every LoB of
            the test cases (all designed to be feasible).
        Source: R RData dumps (tests/data/r_reference/*/*/severity_fits.csv), column
            fitting_error = sum of squared return-period deviations, rounded to 2 decimals.
        Expected: fitting error = 0 for every closed-form model of every LoB.
        """
        for case, peril in input_perils():
            fits = pd.read_csv(REFERENCE_DIR / case / peril / "severity_fits.csv")
            closed_form = fits[fits["severity_class"].isin(CLOSED_FORM_MODELS)]
            if closed_form.empty:  # custom-only peril
                continue
            errors = closed_form.groupby(["lob", "severity_class"])["fitting_error"].first()
            self.check_close(f"{case}/{peril}: max closed-form fitting error", errors.max(), 0.0, abs_tol=0.0)


    def test_distribution_reference_is_complete(self):
        """[REF-003] The frozen R distribution reference covers every law and function

        Purpose: the distribution parity tests (DST-001 to DST-003, DST-009, FRQ-005) must
            run on the full grid of cases; a truncated reference would reduce the coverage
            silently.
        Source: tests/data/r_reference/distributions/, written by
            validation/parity/dump_r_distributions.R from the R files 0-DistributionS4.R and
            1-generalfunctions.R.
        Expected: severity.csv covers the 5 R classes (lnorm, Weibull, GPareto, RTPareto,
            Custom) in 16 cases with 208 quantiles; frequency.csv covers Poisson and NegBin
            in 4 cases; oep.csv covers 4 x 16 case pairs at 6 return periods (384 losses).
        """
        folder = REFERENCE_DIR / "distributions"
        severity = pd.read_csv(folder / "severity.csv")
        self.check_equal("severity classes", sorted(severity["law"].unique()),
                         ["Custom", "GPareto", "RTPareto", "Weibull", "lnorm"])
        self.check_equal("severity cases", severity["case"].nunique(), 16)
        self.check_equal("quantiles", int((severity["function"] == "quantile").sum()), 208)
        frequency = pd.read_csv(folder / "frequency.csv")
        self.check_equal("frequency laws", sorted(frequency["distribution"].unique()), ["NegBin", "Poisson"])
        self.check_equal("frequency cases", frequency["case"].nunique(), 4)
        oep = pd.read_csv(folder / "oep.csv")
        self.check_equal("OEP losses", int((oep["function"] == "loss").sum()), 4 * 16 * 6)

    def test_calibration_reference_is_complete(self):
        """[REF-004] The frozen R calibration reference covers every fit path

        Purpose: the calibration parity tests (CAL-001, CAL-003, BUG-005) must run on cases
            that exercise every path of the R fitting functions; a truncated reference would
            reduce the coverage silently.
        Source: tests/data/r_reference/calibration/, written by validation/parity/dump_r_calibration.py
            (R files 2-fit_scenarios_poisson.R, 2-fit_scenarios_negbin.R, optim()).
        Expected: 240 cases (5 Poisson and 5 Negative Binomial frequencies), 960 fits of the
            4 laws, R failures present (Pareto RT with Loss2 = PML), feasible and infeasible
            scenarios; optim.csv holds 11 Nelder-Mead cases (3 with R's default abstol) including the evaluation limit
            (convergence code 1).
        """
        folder = REFERENCE_DIR / "calibration"
        cases = pd.read_csv(folder / "cases.csv", dtype=str)
        fits = pd.read_csv(folder / "r_fits.csv", dtype=str, keep_default_na=False)
        optim = pd.read_csv(folder / "optim.csv")
        self.check_equal("cases", len(cases), 240)
        self.check_equal("frequency cases per law", cases.groupby("frequency")["frequency case"].nunique().to_dict(),
                         {"NegBin": 5, "Poisson": 5})
        self.check_equal("fits", len(fits), 960)
        self.check_equal("laws", sorted(fits["law"].unique()),
                         ["Generalized Pareto", "Lognormal", "Pareto Right Truncated", "Weibull"])
        self.check_true("R failures present", (fits["status"] == "ERROR").sum() > 0,
                        f"{(fits['status'] == 'ERROR').sum()} failures")
        rp1 = cases["rp1"].map(float.fromhex)
        self.check_true("feasible and infeasible scenarios", rp1.min() <= 2.0 and rp1.max() >= 250.0,
                        f"RP1 from {rp1.min()} to {rp1.max()}")
        self.check_equal("optim cases", len(optim), 11)
        self.check_equal("optim abstol values", sorted(optim["abstol"].unique()), [-np.inf, 1e-10])
        self.check_equal("optim convergence codes", sorted(optim["convergence"].unique()), [0, 1])

    def test_simulation_reference_is_complete(self):
        """[REF-005] The frozen R simulation reference covers the quantiles and every R test run

        Purpose: SIM-001, SIM-005, PAR-003 and BUG-007 rely on frozen R results; a truncated
            reference would reduce the coverage silently.
        Source: tests/data/r_reference/simulation/ (validation/parity/dump_r_quantiles.R,
            validation/parity/extract_r_event_years.py from the full-size R catfiles).
        Expected: 8 samples and 144 quantile(type = 4) values; event years of the 8 perils
            of the R test runs (1,000,000 years each) and of their 9 pairs within a run.
        """
        folder = REFERENCE_DIR / "simulation"
        samples = pd.read_csv(folder / "samples.csv", dtype=str)
        quantiles = pd.read_csv(folder / "quantiles.csv", dtype=str)
        events = pd.read_csv(folder / "event_years.csv")
        self.check_equal("samples", samples["sample"].nunique(), 8)
        self.check_equal("quantiles", len(quantiles), 144)
        self.check_equal("perils with event years", int(events["other_peril"].isna().sum()), 8)
        self.check_equal("pairs of perils", int(events["other_peril"].notna().sum()), 9)
        self.check_equal("simulated years", sorted(events["years"].unique()), [1_000_000])
        self.check_equal("perils with an R full-size OEP curve",
                         len(list(REFERENCE_DIR.glob("*/*/aep_oep.csv"))), 8)

    def test_downsizing_reference_is_complete(self):
        """[REF-006] The frozen R downsizing reference covers the synthetic case and every R test run

        Purpose: PAR-004, PAR-005, PAR-006, BUG-009 and OUT-001 rely on frozen R results; a
            truncated reference would reduce the coverage silently.
        Source: tests/data/r_reference/downsizing/ (validation/parity/dump_r_downsizing.R) and, for each
            R test run, remetrica_catfile.csv (validation/parity/extract_r_reference.py, copied byte for
            byte), stec.csv and catfile_aep_oep.csv (validation/parity/dump_r_downsizing.R).
        Expected: synthetic case: 6,021 simulated events, 563 catfile events, 27 rows of the
            downsizing check (25 return periods, mean, standard deviation), 12 STEC values
            (3 statistics x total and 3 LoBs); 8 R catfiles whose event counts match
            catfile_summary.csv, each with stec.csv (3 x (1 + LoBs) values) and
            catfile_aep_oep.csv (1,001 return periods, AEP and OEP of the total and of each LoB).
        """
        folder = REFERENCE_DIR / "downsizing"
        self.check_equal("synthetic simulated events", len(pd.read_csv(folder / "simulation.csv")), 6_021)
        self.check_equal("synthetic catfile events", len(pd.read_csv(folder / "r_catfile.csv")), 563)
        self.check_equal("downsizing check rows", len(pd.read_csv(folder / "r_downsizing_check.csv")), 27)
        self.check_equal("synthetic STEC values", len(pd.read_csv(folder / "r_stec_50000.csv")), 12)
        catfiles = sorted(REFERENCE_DIR.glob("*/*/remetrica_catfile.csv"))
        self.check_equal("R catfiles", len(catfiles), 8)
        for path in catfiles:
            run = f"{path.parts[-3]}/{path.parts[-2]}"
            catfile = pd.read_csv(path)
            lobs = len(catfile.columns) - 3
            summary = pd.read_csv(path.parent / "catfile_summary.csv")
            self.check_equal(f"{run}: catfile events", len(catfile), int(summary["event_rows"].iloc[0]))
            self.check_equal(f"{run}: STEC values", len(pd.read_csv(path.parent / "stec.csv")), 3 * (1 + lobs))
            curves = pd.read_csv(path.parent / "catfile_aep_oep.csv")
            self.check_equal(f"{run}: catfile curves", curves.shape, (1001, 1 + 2 * (1 + lobs)))


if __name__ == "__main__":
    unittest.main()
