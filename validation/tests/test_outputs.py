"""Output files: ReMetrica catfile format, calibration files, run output tree (phase 5)."""

import csv
import tempfile
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from multiline.downsizing.catfile import CatfileError
from multiline.frequency.laws import FrequencyModel
from multiline.reporting.tables import (r_number, severity_table_name, write_calibration, write_frequency,
                                        write_remetrica_catfile)
from multiline.run.orchestration import run
from tests.builders import BASE_CUSTOM, write_peril, write_run_settings
from tests.evidence import TraceableTestCase
from tests.test_downsizing import r_catfile, r_catfile_runs
from tests.test_simulation import R_REFERENCE, synthetic

PERIL_FILES = {
    "calibration": ["Severity_Cargo.csv", "Severity_Cargo_table.csv", "Severity_Hull.csv", "Severity_Liability.csv",
                    "Severity_Property.csv", "fitting_errors.csv", "frequency.csv"],
    "backtests": ["aep_oep_catfile.csv", "aep_oep_full_size.csv", "correlations.csv", "downsizing.csv",
                  "scenarios.csv", "stec.csv"],
}


def read_rows(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.reader(handle))


class TestCatfileFormat(TraceableTestCase):
    def test_number_format(self):
        """[OUT-001] Numbers are written as R writes them in the catfile

        Purpose: the ReMetrica catfile must stay byte-compatible with the files R wrote
            (same import in ReMetrica, same text for the same values).
        Source: R as.character / write.csv (15 significant digits, fixed or scientific
            notation whichever is shorter, e.g. 1e+06); the ReMetrica catfiles of the
            8 R test runs (tests/data/r_reference/<case>/<peril>/remetrica_catfile.csv).
        Expected: 0 -> "0", 1000000 -> "1e+06", 100000 -> "1e+05", 123456 -> "123456",
            1234567.1234567891 -> "1234567.12345679", 0.1 -> "0.1", 2.5e-07 -> "2.5e-07",
            0.0001 -> "1e-04"; Python rewriting the values of each of the 8 R catfiles
            gives R's file text character for character (header, quoted model ID,
            years, event IDs, losses), with Windows line endings (CRLF) as R wrote them
            on the entities' PCs (decision of 2026-12-22); a synthetic catfile has CRLF
            after every line and no bare LF.
        """
        cases = {0.0: "0", 1e6: "1e+06", 1e5: "1e+05", 123456.0: "123456", 1234567.1234567891: "1234567.12345679",
                 0.1: "0.1", 2.5e-07: "2.5e-07", 1e-4: "1e-04"}
        for value, text in cases.items():
            self.check_equal(f"r_number({value!r})", r_number(value), text)
        runs = r_catfile_runs()
        with tempfile.TemporaryDirectory() as tmp:
            for case, peril in runs:
                # R reference files were written with LF; on the entities' Windows PCs R wrote CRLF
                expected = (R_REFERENCE / case / peril / "remetrica_catfile.csv").read_bytes().replace(b"\r\n", b"\n")
                expected = expected.replace(b"\n", b"\r\n")
                written = write_remetrica_catfile(Path(tmp) / f"{case}_{peril}.csv", r_catfile(case, peril))
                self.check_true(f"{case}/{peril}: catfile text identical to R's", written.read_bytes() == expected)
        self.check_equal("R catfiles rewritten", len(runs), 8)
        with tempfile.TemporaryDirectory() as tmp:
            case, peril = runs[0]
            data = write_remetrica_catfile(Path(tmp) / "eol.csv", r_catfile(case, peril)).read_bytes()
            self.check_true("every line ends with CRLF", data.endswith(b"\r\n")
                            and data.count(b"\n") == data.count(b"\r\n"))


class TestCalibrationFiles(TraceableTestCase):
    def test_severity_and_frequency_files(self):
        """[OUT-002] Severity and frequency files hold the ReMetrica parameters of every LoB

        Purpose: ReMetrica is fed with the frequency of the peril and the severity
            parameters of each LoB, in the files R wrote (Frequency.csv, Severity_<LoB>.csv).
        Source: R write.distr (0-DistributionS4.R) and 1.Frequency/Frequency.csv;
            multiline.distributions.remetrica_parameters (proven in phase 2).
        Expected: Severity_Hull.csv = Distribution LogNormal, M_RM, SD_RM, Position_RM
            equal to the calibrated law's ReMetrica parameters (full precision);
            Liability: Generalized Pareto, Scale_RM, Shape_RM, Position_RM; Property:
            Weibull, Scale_RM, Shape_RM, Position_RM; frequency.csv: Poisson, mean 0.1,
            variance 0.1; Negative Binomial mean 0.08, variance 0.16: columns
            Param.NB.r.r 0.08 and Param.NB.p.p 0.5 as in R, plus the variance;
            fitting_errors.csv: one row per LoB and fitted law (3 scenario LoBs x 4
            laws + 1 custom LoB = 13 rows), exactly one chosen law per LoB.
        """
        with tempfile.TemporaryDirectory() as tmp:
            _, calibration = synthetic(tmp, custom=BASE_CUSTOM)
            folder = Path(tmp) / "calibration"
            write_calibration(folder, calibration)
            expected_header = {"Hull": ("LogNormal", ["M_RM", "SD_RM", "Position_RM"]),
                               "Liability": ("Generalized Pareto", ["Scale_RM", "Shape_RM", "Position_RM"]),
                               "Property": ("Weibull", ["Scale_RM", "Shape_RM", "Position_RM"])}
            for lob, (name, columns) in expected_header.items():
                rows = read_rows(folder / f"Severity_{lob}.csv")
                self.check_equal(f"{lob} header", rows[0], ["Distribution", *columns])
                self.check_equal(f"{lob} law", rows[1][0], name)
                parameters = calibration.lobs[lob].severity.remetrica_parameters()
                self.check_equal(f"{lob} parameters", [float(value) for value in rows[1][1:]],
                                 [parameters[column] for column in columns])
            self.check_equal("Poisson frequency.csv", read_rows(folder / "frequency.csv"),
                             [["Distribution", "Mean", "Variance"], ["Poisson", "0.1", "0.1"]])
            fits = pd.read_csv(folder / "fitting_errors.csv")
            self.check_equal("fitting error rows", len(fits), 13)
            self.check_equal("one chosen law per LoB", fits[fits["chosen"] == "yes"].groupby("lob").size().tolist(),
                             [1, 1, 1, 1])
            path = write_frequency(Path(tmp) / "nb.csv", FrequencyModel("Negative Binomial", 0.08, 0.16))
            rows = read_rows(path)
            self.check_equal("Negative Binomial header", rows[0],
                             ["Distribution", "Mean", "Variance", "Param.NB.r.r", "Param.NB.p.p"])
            self.check_equal("Negative Binomial values", [float(value) for value in rows[1][1:]],
                             [0.08, 0.16, 0.08, 0.5])

    def test_custom_tables_do_not_overwrite_each_other(self):
        """[BUG-008] Each custom LoB has its own table, referenced by a relative name

        Purpose: R wrote the table of a custom LoB to "Custom Distribution-<current
            second>.csv" with its absolute path: two custom LoBs calibrated in the same
            second shared one file, the second table overwriting the first (both
            Severity files pointed to the last LoB's table), and the path only worked on
            the machine of the run.
        Source: R write.distr(Custom) (0-DistributionS4.R); R test run
            mixed/Construction: Severity_Engineering_CAR.csv and
            Severity_Liability_General.csv both point to "Custom Distribution-
            2026.12.20-17.37.42.csv", which holds the Liability_General table.
        Expected: two custom LoBs (Cargo, Marine) with different tables: files
            Severity_Cargo_table.csv and Severity_Marine_table.csv, each referenced by
            its own Severity file under its bare name, each holding its LoB's percentiles
            and losses (11 rows, no header, as R).
        """
        custom = {"Cargo": BASE_CUSTOM["Cargo"], "Marine": {"losses": np.linspace(1e6, 9e7, 11), "mf": 0.0}}
        with tempfile.TemporaryDirectory() as tmp:
            _, calibration = synthetic(tmp, custom=custom)
            folder = Path(tmp) / "calibration"
            write_calibration(folder, calibration)
            for lob, values in custom.items():
                rows = read_rows(folder / f"Severity_{lob}.csv")
                self.check_equal(f"Severity_{lob}.csv", rows,
                                 [["Distribution", "filename"], ["Custom Distribution", severity_table_name(lob)]])
                table = read_rows(folder / severity_table_name(lob))
                self.check_equal(f"{lob} table rows", len(table), 11)
                self.check_equal(f"{lob} table losses", [float(row[1]) for row in table], values["losses"].tolist())
                self.check_equal(f"{lob} table percentiles", [float(row[0]) for row in table],
                                 np.linspace(0.0, 1.0, 11).tolist())


class TestRunOutputs(TraceableTestCase):
    def test_output_tree(self):
        """[OUT-003] A run writes the catfile, the backtests and the summary of every peril

        Purpose: integration of the downsizing and of the outputs in the run: one
            folder per peril (path of the peril folder in the inputs) with calibration,
            backtests, catfile and plots; summary.xlsx at the run root; full-size
            catfile and plots following the Run settings.
        Source: migration plan (phase 5, output layout validated on 2026-12-20); R
            output folders 1.Frequency, 2.Severity, 3.Reporting.
        Expected: 10,000 simulated years, 1,000 catfile years, two perils first
            and second (both with plots and the full-size catfile; the first lists its LoBs
            in the correlation file in the order Property, Hull, Cargo, Liability): exit code 0; per peril the 7 calibration files and 6 backtest files
            listed in PERIL_FILES, the ReMetrica catfile named as R (without the legal
            entity) with Model_ID, Year, EventID then the LoBs in the correlation file
            order, years within 1..1,000 and IDs from the first event ID, and the
            full-size catfile Ren<year>_..._fullsize_catfile.csv with Windows line endings
            (CRLF, as R's fwrite on Windows); plots: 5 PNG (total + 4
            LoBs) for the first peril; summary.xlsx with the sheets Perils (2 rows, catfile
            events and STEC > 0), STEC (2 x 5 rows) and Issues.
        """
        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            order = ["Property", "Hull", "Cargo", "Liability"]
            write_peril(inputs / "first", custom=BASE_CUSTOM, order={"corr": order})
            write_peril(inputs / "second", custom=BASE_CUSTOM, parameters={"zone": "Germany",
                                                                                     "first_event_id": 500_001})
            write_run_settings(inputs, {"simulated_years": 10_000, "catfile_years": 1_000,
                                        "full_size_catfile": "Yes"})
            output = Path(tmp) / "out"
            with self.assertLogs("multiline", level="INFO"):
                exit_code = run(inputs, output_dir=output)
            self.check_equal("exit code", exit_code, 0)
            for name, first_id in (("first", 1), ("second", 500_001)):
                folder = output / name
                for sub, files in PERIL_FILES.items():
                    self.check_equal(f"{name}/{sub}", sorted(path.name for path in (folder / sub).iterdir()), files)
                catfiles = sorted(path.name for path in (folder / "catfile").iterdir())
                self.check_equal(f"{name}: two catfiles", len(catfiles), 2)
                remetrica = [file for file in catfiles if not file.endswith("_fullsize_catfile.csv")][0]
                self.check_true(f"{name}: catfile name", remetrica.endswith("_XX_EUR_FRA.csv")
                                or remetrica.endswith("_XX_EUR_DEU.csv"), remetrica)
                frame = pd.read_csv(folder / "catfile" / remetrica)
                expected_columns = ["Model_ID", "Year", "EventID", *(order if name == "first" else
                                                                    ["Cargo", "Hull", "Liability", "Property"])]
                self.check_equal(f"{name}: catfile columns", list(frame.columns), expected_columns)
                self.check_true(f"{name}: years within 1..1,000", frame["Year"].between(1, 1000).all())
                self.check_equal(f"{name}: event IDs", frame["EventID"].tolist(),
                                 list(range(first_id, first_id + len(frame))))
                self.check_true(f"{name}: Model_ID quoted", (folder / "catfile" / remetrica).read_text()
                                .splitlines()[1].startswith('"Local_MM_v.1",'))
            full_size = [path for path in (output / "first" / "catfile").iterdir()
                         if path.name.endswith("_fullsize_catfile.csv")][0].read_bytes()
            self.check_true("full-size catfile in CRLF", full_size.count(b"\n") == full_size.count(b"\r\n") > 1)
            self.check_true("full-size catfile name", any(path.name.startswith("Ren2027_") and
                                                         path.name.endswith("_fullsize_catfile.csv")
                                                         for path in (output / "first" / "catfile").iterdir()))
            self.check_equal("plots of the first peril", len(list((output / "first" / "plots").glob("*.png"))),
                             5)
            summary = pd.read_excel(output / "summary.xlsx", sheet_name=None)
            self.check_equal("summary sheets", list(summary), ["Perils", "STEC", "Issues"])
            self.check_equal("summary perils", summary["Perils"]["peril"].tolist(), ["first", "second"])
            self.check_true("catfile events and STEC filled", (summary["Perils"]["catfile events"] > 0).all()
                            and (summary["Perils"]["STEC (catfile)"] > 0).all())
            self.check_equal("STEC rows", len(summary["STEC"]), 10)

    def test_catfile_error_is_reported(self):
        """[OUT-004] A catfile that cannot be written puts its peril in error, the other perils go on

        Purpose: "no blocking error": a problem on one peril is reported in the log,
            input_checks.csv and summary.xlsx, and the run still writes the other perils.
        Source: migration plan (error handling decision of 2026-12-20).
        Expected: the downsizing of the first of two perils raises CatfileError: code
            OUT-CATFILE for that peril in input_checks.csv, status ERROR in summary.xlsx,
            no catfile for it; the second peril has its catfile; exit code 1.
        """
        import multiline.run.peril as peril_run
        real = peril_run.build_catfile
        calls = []

        def failing_first(result, *args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise CatfileError("4,000 catfile events but only 10 event IDs (1 to 10)")
            return real(result, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            inputs = Path(tmp) / "inputs"
            write_peril(inputs / "first")
            write_peril(inputs / "second", parameters={"zone": "Germany"})
            write_run_settings(inputs, {"simulated_years": 10_000, "catfile_years": 1_000, "plots": "No"})
            output = Path(tmp) / "out"
            with mock.patch.object(peril_run, "build_catfile", failing_first), \
                    self.assertLogs("multiline", level="INFO"):
                # one peril at a time: the patched build_catfile exists in this process only
                exit_code = run(inputs, output_dir=output, workers=1)
            checks = pd.read_csv(output / "input_checks.csv")
            summary = pd.read_excel(output / "summary.xlsx", sheet_name="Perils").set_index("peril")
            self.check_equal("exit code", exit_code, 1)
            self.check_true("OUT-CATFILE for the first peril",
                            ((checks["peril"] == "first") & (checks["code"] == "OUT-CATFILE")).any())
            self.check_equal("status of the first peril", summary.loc["first", "status"], "ERROR")
            self.check_true("no catfile for the first peril", not (output / "first" / "catfile").exists())
            self.check_equal("catfile of the second peril", len(list((output / "second" / "catfile").glob("*.csv"))), 1)
            self.check_true("no plots when disabled", not (output / "second" / "plots").exists())
