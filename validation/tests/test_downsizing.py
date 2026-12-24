"""Downsizing of the simulation to the ReMetrica catfile, STEC and downsizing backtest (phase 5)."""

import csv
import math

import numpy as np
import pandas as pd

from multiline.downsizing.backtest import (CATFILE_RETURN_PERIODS, catfile_curves, downsizing_backtest,
                                           r_order_statistic, r_sd, stec)
from multiline.downsizing.catfile import Catfile, CatfileError, build_catfile, kept_years
from multiline.simulation.losses import SimulationResult, TOTAL, sequential_sums, simulate_peril
from tests.evidence import TraceableTestCase
from tests.test_simulation import R_REFERENCE, R_YEARS, TEST_INPUTS, Z_BOUND, calibrated

SYNTHETIC = R_REFERENCE / "downsizing"
R_CATFILE_YEARS = 50_000      # catfile size of the R test runs


def result_of(lob_names, years, event_years, losses):
    return SimulationResult(list(lob_names), years, np.asarray(event_years, dtype=np.int64),
                            np.asarray(losses, dtype=float), np.eye(len(lob_names)), "test", 0.0)


def hexa(text):
    return float.fromhex(text)


def r_synthetic_simulation():
    with open(SYNTHETIC / "simulation.csv", newline="") as handle:
        lines = list(csv.reader(handle))
    years = [int(line[0]) for line in lines[1:]]
    losses = [[hexa(value) for value in line[2:]] for line in lines[1:]]
    return result_of(lines[0][2:], 20_000, years, losses)


def r_catfile(case, peril):
    """R's own ReMetrica catfile of a test run, as a Catfile."""
    frame = pd.read_csv(R_REFERENCE / case / peril / "remetrica_catfile.csv")
    lobs = [name for name in frame.columns if name not in ("Model_ID", "Year", "EventID")]
    years = frame["Year"].to_numpy(np.int64)
    return Catfile(lobs, R_CATFILE_YEARS, np.unique(years), years, frame["EventID"].to_numpy(np.int64),
                   frame[lobs].to_numpy(float))


def r_catfile_runs():
    return [(path.parts[-3], path.parts[-2]) for path in sorted(R_REFERENCE.glob("*/*/remetrica_catfile.csv"))]


class TestDownsizingRule(TraceableTestCase):
    def test_kept_years(self):
        """[DWN-001] The catfile keeps one simulated year in k, by rank of total AEP, as R

        Purpose: the downsizing must keep the same years as R: the catfile then has the
            same AEP distribution as the full simulation, rank for rank.
        Source: 3-random_loss_generator.R: l_order <- order(AEP); l_order[seq(0, n,
            by = n / CF)]; sort (R order() keeps ties in year order).
        Expected: 10 simulated years with total AEP 5, 0, 3, 0, 9, 1, 0, 7, 2, 4 and 5
            catfile years: sorted AEP 0 (year 2), 0 (4), 0 (7), 1 (6), 2 (9), 3 (3),
            4 (10), 5 (1), 7 (8), 9 (5), ties in year order; ranks 2, 4, 6, 8, 10 are
            years 4, 6, 3, 1, 5, returned sorted: 1, 3, 4, 5, 6; with 1 catfile year, the largest only (year 5); 10 catfile
            years, every year. 10 simulated years for 3 or 20 catfile years: CatfileError
            (not a multiple / more catfile years than simulated).
        """
        aep = np.array([5, 0, 3, 0, 9, 1, 0, 7, 2, 4], dtype=float)
        self.check_equal("5 catfile years", kept_years(aep, 5).tolist(), [1, 3, 4, 5, 6])
        self.check_equal("1 catfile year", kept_years(aep, 1).tolist(), [5])
        self.check_equal("10 catfile years", kept_years(aep, 10).tolist(), list(range(1, 11)))
        for catfile_years in (3, 20):
            with self.assertRaises(CatfileError):
                kept_years(aep, catfile_years)
        self.check_true("not a multiple / too many catfile years refused", True)

    def test_build_catfile(self):
        """[DWN-002] The catfile holds the events of the kept years, renumbered, in the catfile column order

        Purpose: content of the ReMetrica catfile: events of the kept years only, years
            renumbered 1 to catfile years in simulated order, events without loss
            removed, event IDs from the first event ID of the peril, LoB columns in the
            order of the correlation matrix file.
        Source: 3-random_loss_generator.R (res_CF_dwnzd: rowSums > 0, EventID =
            eventIDmin + 1:n - 1, Year = dwnzd_sim_years; columns in Distributions order
            of the correlation file).
        Expected: 4 simulated years, 2 catfile years; events (year: A, B) 1: (1, 0),
            2: (5, 0), 3: (0, 2), 4: (0, 3), 4: (0, 0), 4: (4, 1). Total AEP 1, 5, 2, 8:
            ranks 2 and 4 are years 3 and 4, renumbered 1 and 2; the event without loss
            is removed; catfile events (year, ID, B, A) = (1, 101, 2, 0), (2, 102, 3, 0),
            (2, 103, 1, 4) with first event ID 101 and columns B, A; catfile AEP (total,
            B, A) (2, 2, 0) and (8, 4, 4), OEP (2, 2, 0) and (5, 3, 4).
        """
        result = result_of(["A", "B"], 4, [1, 2, 3, 4, 4, 4],
                           [[1, 0], [5, 0], [0, 2], [0, 3], [0, 0], [4, 1]])
        catfile = build_catfile(result, 2, 101, 200, ["B", "A"])
        self.check_equal("kept simulated years", catfile.kept_years.tolist(), [3, 4])
        self.check_equal("catfile years of the events", catfile.event_years.tolist(), [1, 2, 2])
        self.check_equal("event IDs", catfile.event_ids.tolist(), [101, 102, 103])
        self.check_equal("losses (columns B, A)", catfile.losses.tolist(), [[2, 0], [3, 0], [1, 4]])
        self.check_equal("columns", catfile.curve_names, [TOTAL, "B", "A"])
        aep, oep = catfile.annual()
        self.check_equal("catfile AEP (total, B, A)", aep.tolist(), [[2, 2, 0], [8, 4, 4]])
        self.check_equal("catfile OEP (total, B, A)", oep.tolist(), [[2, 2, 0], [5, 3, 4]])

    def test_event_id_range(self):
        """[DWN-003] More catfile events than event IDs is an error, never a silent overflow

        Purpose: ReMetrica needs unique event IDs within the range of the peril; R had
            this check commented out and could write IDs beyond the range.
        Source: 3-random_loss_generator.R (commented check on eventIDmax); peril
            parameters first / last event ID.
        Expected: 3 catfile events with IDs 101 to 102 (2 IDs): CatfileError naming
            both numbers; with IDs 101 to 103: catfile built, last ID 103.
        """
        result = result_of(["A"], 2, [1, 1, 2], [[1], [2], [3]])
        with self.assertRaises(CatfileError) as raised:
            build_catfile(result, 2, 101, 102)
        self.check_true("error message", "3 catfile events but only 2 event IDs" in str(raised.exception),
                        str(raised.exception))
        self.check_equal("last event ID", int(build_catfile(result, 2, 101, 103).event_ids[-1]), 103)

    def test_sequential_annual_sums(self):
        """[DWN-004] Annual losses add the events of a year one by one, in their order, as R

        Purpose: R sums the events of a year in their order (data.table sum by Year);
            another order changes the last bit of some annual losses and therefore of
            the AEP, the STEC and the downsizing (which years are kept).
        Source: create_STEC_AEP_OEP_per_lob and get_AEP_OEP (3-random_loss_
            generatorfunctions.R); measured: np.add.reduceat differed from R on 77 of
            the 2,692 years of R's mixed/Marine catfile.
        Expected: on 20,000 random events in 3,000 years (up to 20 events a year), the
            annual sums equal a plain Python loop adding the events in order, bit for bit.
        """
        rng = np.random.default_rng(5)
        counts = rng.integers(1, 21, 3_000)
        values = rng.lognormal(14, 2, (int(counts.sum()), 2))
        starts = np.r_[0, np.cumsum(counts)[:-1]]
        expected = []
        for start, count in zip(starts, counts):
            total = np.zeros(2)
            for row in values[start:start + count]:
                total = total + row
            expected.append(total)
        self.check_true("sums equal to the ordered loop, bit for bit",
                        np.array_equal(sequential_sums(values, starts), np.array(expected)))


class TestStec(TraceableTestCase):
    def test_stec_uses_the_catfile_years(self):
        """[BUG-009] The STEC uses the catfile years of the run, not a hard-coded 50,000

        Purpose: R computed the AEP of the catfile, hence the STEC (AEP at RP 200 minus
            the mean annual loss), as if it always had 50,000 years: with another catfile
            size, the missing years were filled with zeros up to 50,000 and the STEC was
            wrong.
        Source: create_STEC_AEP_OEP_per_lob (tmp_missing_year <- setdiff(1:50000, ...),
            ceiling(1 / RP * 50000)); R synthetic case with 2,000 catfile years
            (tests/data/r_reference/downsizing/r_stec_50000.csv, validation/parity/dump_r_downsizing.R).
        Expected: with R's 50,000 years emulated, Python gives R's STEC of the synthetic
            catfile bit for bit (12 values); with the true 2,000 years, the AEP at RP 200
            is the 10th largest annual loss and the mean is over 2,000 years: total STEC
            25,956,395 instead of R's 3,189,602.
        """
        catfile = build_catfile(r_synthetic_simulation(), 2_000, 1_001, 10 ** 9)
        emulated = Catfile(catfile.lob_names, 50_000, catfile.kept_years, catfile.event_years, catfile.event_ids,
                           catfile.losses)
        python = stec(emulated)
        with open(SYNTHETIC / "r_stec_50000.csv", newline="") as handle:
            for statistic, column, value in list(csv.reader(handle))[1:]:
                values = python[TOTAL if column == "Total" else column]
                actual = values[("Mean", "AEP 200", "STEC").index(statistic)]
                self.check_equal(f"R 50,000-year STEC: {statistic} {column}", actual, hexa(value))
        self.check_close("R total STEC (50,000 years)", python[TOTAL][2], 3_189_602, abs_tol=1)
        aep, _ = catfile.annual()
        tenth = np.sort(aep[:, 0])[::-1][9]
        mean, aep_200, total_stec = stec(catfile)[TOTAL]
        self.check_equal("AEP 200 with 2,000 years = 10th largest annual loss", aep_200, tenth)
        self.check_close("mean over 2,000 years", mean, aep[:, 0].sum() / 2_000, rel_tol=1e-12)
        self.check_close("Python total STEC (2,000 years)", total_stec, 25_956_395, abs_tol=1)

    def test_r_order_statistic_and_sd(self):
        """[DWN-005] Catfile return period losses and standard deviation are computed as in R

        Purpose: the AEP / OEP of the catfile and the downsizing backtest use R's
            conventions, so that the figures can be compared with R's reports.
        Source: create_STEC_AEP_OEP_per_lob: sort(x, decreasing = TRUE)[ceiling(1 / RP
            * years)]; R sd() (sum of squared deviations from mean(), over n - 1).
        Expected: years 10, values 1 to 10: RP 1 -> 10 (rank 10, smallest), RP 2 -> 6
            (rank 5), RP 3 -> 7 (rank 4), RP 10 -> 10 (rank 1); sd of 1..10 = 3.0276503540974917.
        """
        values = np.arange(1, 11, dtype=float)
        self.check_equal("losses at RP 1, 2, 3, 10", r_order_statistic(values, [1, 2, 3, 10], 10).tolist(),
                         [1.0, 6.0, 7.0, 10.0])
        self.check_close("sd of 1..10", r_sd(values), 3.0276503540974917, rel_tol=1e-15)


class TestParityWithR(TraceableTestCase):
    def test_synthetic_case_bit_for_bit(self):
        """[PAR-004] Downsizing a simulation gives R's catfile and R's downsizing check, bit for bit

        Purpose: exact parity of the downsizing with R on the same simulation: same kept
            years, same events, same IDs, same losses; same AEP check before / after
            downsizing (return periods, mean, standard deviation).
        Source: R code of 3-random_loss_generator.R run verbatim by
            validation/parity/dump_r_downsizing.R on a synthetic simulation (set.seed(1), 20,000
            years, Poisson 0.3, 3 LoBs, 2,000 catfile years, first event ID 1,001), every
            number frozen in hexadecimal (tests/data/r_reference/downsizing).
        Expected: 563 catfile events; years, event IDs and losses equal to R bit for bit;
            the 25 return period losses, mean and standard deviation of the total AEP,
            before and after downsizing, equal to R bit for bit (54 values).
        """
        result = r_synthetic_simulation()
        catfile = build_catfile(result, 2_000, 1_001, 10 ** 9)
        with open(SYNTHETIC / "r_catfile.csv", newline="") as handle:
            lines = list(csv.reader(handle))[1:]
        self.check_equal("catfile events", catfile.events, 563)
        self.check_equal("R catfile events", len(lines), 563)
        self.check_equal("years", catfile.event_years.tolist(), [int(line[1]) for line in lines])
        self.check_equal("event IDs", catfile.event_ids.tolist(), [int(line[2]) for line in lines])
        self.check_true("losses bit for bit", np.array_equal(
            catfile.losses, np.array([[hexa(value) for value in line[3:]] for line in lines])))
        rows = {row.statistic: row for row in downsizing_backtest(result, catfile)
                if row.column == TOTAL and row.curve == "AEP"}
        compared = 0
        with open(SYNTHETIC / "r_downsizing_check.csv", newline="") as handle:
            for rp, full, down in list(csv.reader(handle))[1:]:
                row = rows[{"PP_mean": "mean", "PP_sd": "standard deviation"}.get(rp, f"RP {rp}")]
                self.check_equal(f"{rp} full size (M)", row.full_size / 1e6, hexa(full))
                self.check_equal(f"{rp} catfile (M)", row.catfile / 1e6, hexa(down))
                compared += 2
        self.check_equal("values compared", compared, 54)

    def test_stec_of_the_r_catfiles(self):
        """[PAR-005] The STEC, AEP and OEP of R's own catfiles are reproduced bit for bit

        Purpose: same catfile -> same STEC and same catfile curves as R, on the 8 perils
            of the R test runs (one to five LoBs, Poisson and Negative Binomial, custom
            LoBs).
        Source: ReMetrica catfiles written by the R test runs
            (tests/data/r_reference/<case>/<peril>/remetrica_catfile.csv) and R
            create_STEC_AEP_OEP_per_lob run on them by validation/parity/dump_r_downsizing.R
            (stec.csv, catfile_aep_oep.csv, in hexadecimal).
        Expected: 8 perils; mean annual loss, AEP at RP 200 and STEC of the total and
            of every LoB equal to R bit for bit; AEP and OEP at the 1,001 return periods
            (1 to 1,000 and 2,000) equal to R bit for bit.
        """
        runs = r_catfile_runs()
        for case, peril in runs:
            folder = R_REFERENCE / case / peril
            catfile = r_catfile(case, peril)
            python = stec(catfile)
            with open(folder / "stec.csv", newline="") as handle:
                for statistic, column, value in list(csv.reader(handle))[1:]:
                    values = python[TOTAL if column == "Total" else column]
                    self.check_equal(f"{case}/{peril} {statistic} {column}",
                                     values[("Mean", "AEP 200", "STEC").index(statistic)], hexa(value))
            curves = catfile_curves(catfile)
            with open(folder / "catfile_aep_oep.csv", newline="") as handle:
                lines = list(csv.reader(handle))
            self.check_equal(f"{case}/{peril} return periods", [int(line[0]) for line in lines[1:]],
                             CATFILE_RETURN_PERIODS)
            for position, name in enumerate(lines[0][1:], start=1):
                curve, column = name.split("_", 1)
                index = catfile.curve_names.index(TOTAL if column == "Total" else column)
                self.check_true(f"{case}/{peril} {name} at 1,001 return periods",
                                np.array_equal(curves[curve][:, index], [hexa(line[position]) for line in lines[1:]]))
        self.check_equal("R catfiles compared", len(runs), 8)

    def test_python_stec_matches_r(self):
        """[PAR-006] The STEC of the Python catfile matches R's statistically

        Purpose: end to end (calibration, simulation, downsizing), the Python catfile
            gives the same capital figures as R's on the R test runs.
        Source: R STEC of the test runs (stec.csv, R catfiles of 50,000 years
            downsized from 1,000,000 years); Python: same inputs, 1,000,000 years,
            downsized to 50,000.
        Expected: for every peril and column (total and LoBs), R's AEP at RP 200 is
            reached by the Python full simulation in about 1 year in 200: two-sample
            z-score within +/-4.5; the Python and R mean annual losses within 4.5
            standard errors (28 columns: 8 totals, 20 LoBs); the Python catfile STEC
            within 10 % of R's for the total.
            Sample sizes: Python 1,000,000 years; R 1,000,000 years for the total (the
            downsizing keeps the ranks of the total AEP: the catfile AEP at RP 200 is the
            1,000,000-year one) but 50,000 years for a LoB (the kept years are chosen on
            the total, so a LoB of the catfile is a 50,000-year sample).
        """
        compared = 0
        for case, peril_name in r_catfile_runs():
            peril, calibration = calibrated(TEST_INPUTS / case / peril_name)
            result = simulate_peril(peril, calibration, R_YEARS)
            parameters = peril.parameters
            catfile = build_catfile(result, R_CATFILE_YEARS, parameters.first_event_id, parameters.last_event_id,
                                    peril.catfile_lob_names)
            python = stec(catfile)
            aep, _ = result.annual()
            p = 1 / 200
            with open(R_REFERENCE / case / peril_name / "stec.csv", newline="") as handle:
                r_values = {(statistic, column): hexa(value) for statistic, column, value in list(csv.reader(handle))[1:]}
            for column in catfile.curve_names:
                r_column = "Total" if column == TOTAL else column
                r_years = R_YEARS if column == TOTAL else R_CATFILE_YEARS
                sample = aep[:, result.curve_names.index(column)]
                reached = int(np.count_nonzero(sample >= r_values[("AEP 200", r_column)]))
                z_score = (reached / R_YEARS - p) / math.sqrt(p * (1 - p) * (1 / R_YEARS + 1 / r_years))
                self.check_true(f"{case}/{peril_name} {column}: R AEP 200 {r_values[('AEP 200', r_column)]:,.0f}",
                                abs(z_score) <= Z_BOUND, f"reached in {reached:,} Python years, z = {z_score:.2f}")
                error = math.sqrt(sample.var() * (1 / R_YEARS + 1 / r_years))
                z_mean = (sample.mean() - r_values[("Mean", r_column)]) / error
                self.check_true(f"{case}/{peril_name} {column}: mean annual loss", abs(z_mean) <= Z_BOUND,
                                f"Python {sample.mean():,.0f}, R {r_values[('Mean', r_column)]:,.0f}, z = {z_mean:.2f}")
                compared += 1
            self.check_close(f"{case}/{peril_name}: total STEC Python vs R", python[TOTAL][2],
                             r_values[("STEC", "Total")], rel_tol=0.10)
        self.check_equal("columns compared (8 perils: 8 totals and 20 LoBs)", compared, 28)
