"""Frequency model: choice of the law, miss-factor thinning, parity with R."""

import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from multiline.frequency.laws import NEGATIVE_BINOMIAL, POISSON, minimum_return_period, peril_frequency, thin
from multiline.inputs.reading import find_peril_dirs, load_peril
from converted_inputs import converted_test_cases
from tests.evidence import TraceableTestCase

DATA_DIR = Path(__file__).resolve().parent / "data"
R_CLASS = {"Poisson": POISSON, "NegBin": NEGATIVE_BINOMIAL}


def r_parameters(model):
    """Parameters of a frequency model as stored by R (Poisson: mean; NegBin: r, p)."""
    if model.distribution == POISSON:
        return {"mean": model.mean}
    return {"r": model.r, "p": model.p}


class FrequencyTest(TraceableTestCase):
    def test_peril_frequency_matches_r(self):
        """[FRQ-001] Peril frequency law and parameters match the R tool

        Purpose: same choice Poisson / Negative Binomial and same NegBin parameters as R.
        Source: R RData dumps tests/data/r_reference/*/*/frequency.csv (I.Frequency, freq_n);
            R rule: Poisson if mean >= variance, else NegBin by moments (p = mean/variance,
            r = mean p / (1 - p)).
        Expected: same law for every peril of the 3 test cases; parameters equal to R within
            1e-12 (relative).
        """
        for case_dir in sorted(converted_test_cases().iterdir()):
            for peril_dir in find_peril_dirs(case_dir):
                label = f"{case_dir.name}/{peril_dir.name}"
                reference = pd.read_csv(DATA_DIR / "r_reference" / case_dir.name / peril_dir.name / "frequency.csv")
                row = reference.iloc[0]
                peril, _ = load_peril(peril_dir)
                model = peril_frequency(peril.parameters.frequency_mean, peril.parameters.frequency_variance)
                self.check_equal(f"{label}: law", model.distribution, R_CLASS[row["distribution"]])
                for name, value in r_parameters(model).items():
                    self.check_close(f"{label}: {name}", value, row[name], rel_tol=1e-12)

    def test_lob_thinning_matches_r(self):
        """[FRQ-002] Per-LoB thinned frequencies match the R tool

        Purpose: the frequency of the events hitting each LoB (after the miss factor) drives
            the severity fit; it must be identical to R.
        Source: R RData dumps tests/data/r_reference/*/*/lob_frequency.csv (LoB$Freq$Freq).
        Expected: same law and parameters (Poisson mean, NegBin r and p) as R for every scenario
            LoB of the 3 test cases, within 1e-12 (relative).
        """
        for case_dir in sorted(converted_test_cases().iterdir()):
            for peril_dir in find_peril_dirs(case_dir):
                reference = pd.read_csv(DATA_DIR / "r_reference" / case_dir.name / peril_dir.name / "lob_frequency.csv")
                peril, _ = load_peril(peril_dir)
                model = peril_frequency(peril.parameters.frequency_mean, peril.parameters.frequency_variance)
                for lob, rows in reference.groupby("lob"):
                    label = f"{case_dir.name}/{peril_dir.name}/{lob}"
                    thinned = thin(model, peril.lobs[lob].miss_factor)
                    self.check_equal(f"{label}: law", thinned.distribution, R_CLASS[rows["distribution"].iloc[0]])
                    expected = dict(zip(rows["parameter"], rows["value"]))
                    if pd.isna(rows["parameter"]).all():  # custom LoB: R stores no frequency object
                        continue
                    for name, value in r_parameters(thinned).items():
                        self.check_close(f"{label}: {name}", value, expected[name], rel_tol=1e-12)

    def test_thinning_formula_by_simulation(self):
        """[FRQ-003] The thinning formulas agree with a direct simulation

        Purpose: validate the documented formulas independently of R: removing each event with
            probability mf from a Poisson / NegBin count gives the stated mean and variance.
        Source: technical documentation, frequency section (thinned NegBin mean (1-mf) mu and
            variance (1-mf)(s2 - (s2 - mu) mf)).
        Expected: simulated mean and variance of the thinned counts (2,000,000 years, seed 1)
            within 1.5% of the formulas, for Poisson (0.5) and NegBin (mean 0.5, variance 1.5),
            miss factors 0.25 and 0.6.
        """
        rng = np.random.default_rng(1)
        years = 2_000_000
        for mean, variance in ((0.5, 0.5), (0.5, 1.5)):
            model = peril_frequency(mean, variance)
            if model.distribution == POISSON:
                counts = rng.poisson(mean, years)
            else:
                counts = rng.negative_binomial(model.r, model.p, years)
            for miss_factor in (0.25, 0.6):
                kept = rng.binomial(counts, 1 - miss_factor)
                expected = thin(model, miss_factor)
                label = f"{model.distribution} ({mean}, {variance}), mf {miss_factor}"
                self.check_close(f"{label}: mean", kept.mean(), expected.mean, rel_tol=0.015)
                self.check_close(f"{label}: variance", kept.var(), expected.variance, rel_tol=0.015)

    def test_minimum_return_period(self):
        """[FRQ-004] Minimum return period = 1 / P(at least one event)

        Purpose: the feasibility check (CHK-FEASIBILITY) relies on the probability of having at
            least one event in a year.
        Source: Poisson P(N = 0) = exp(-lambda); NegBin P(N = 0) = p^r (R dnbinom(0, r, p)).
        Expected: closed forms 1/(1 - exp(-0.02)) = 50.5017 and 1/(1 - (2/3)^0.08) = 31.33; the
            NegBin value checked against a simulation of 4,000,000 years within 1%.
        """
        poisson = thin(peril_frequency(0.04, 0.04), 0.5)
        self.check_close("Poisson: minimum return period", minimum_return_period(poisson), 50.5017, abs_tol=1e-4)
        negbin = thin(peril_frequency(0.08, 0.16), 0.5)
        self.check_close("NegBin: p", negbin.p, 2 / 3, rel_tol=1e-12)
        self.check_close("NegBin: r", negbin.r, 0.08, rel_tol=1e-12)
        self.check_close("NegBin: minimum return period", minimum_return_period(negbin), 31.33, abs_tol=0.01)
        rng = np.random.default_rng(2)
        share = (rng.negative_binomial(negbin.r, negbin.p, 4_000_000) > 0).mean()
        self.check_close("NegBin: simulated 1 / P(N >= 1)", 1 / share, minimum_return_period(negbin), rel_tol=0.01)


if __name__ == "__main__":
    unittest.main()
