"""Integrity of the frozen R reference extracts used by the parity tests."""

import unittest
from pathlib import Path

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
            (tools/run_r_reference.py + tools/extract_r_reference.py, R tool PS6 multiline).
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
            tools/dump_r_distributions.R from the R files 0-DistributionS4.R and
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


if __name__ == "__main__":
    unittest.main()
