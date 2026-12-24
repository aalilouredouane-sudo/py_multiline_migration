"""Automatic detection of the CSV regional format."""

import tempfile
import unittest
from pathlib import Path

from multiline.inputs.csv_format import CsvFormatError, parse_number, read_csv_table
from tests.evidence import TraceableTestCase


class CsvDetectionTest(TraceableTestCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def write(self, text, name="file.csv", encoding="utf-8"):
        path = self.folder / name
        path.write_bytes(text.encode(encoding))
        return path

    def read_numbers(self, text, **kwargs):
        table, csv_format = read_csv_table(self.write(text, **kwargs))
        numbers = [parse_number(cell, csv_format.decimal) for cell in table.iloc[:, 1]]
        return table, csv_format, numbers

    def test_english_format(self):
        """[INP-001] English CSV (comma separator, dot decimal) is detected

        Purpose: entities no longer declare the CSV format; English files must be read as such.
        Source: R tool input formats (user_choice "Input.format": English = comma separator
            and dot decimal); detection rule in multiline/inputs/csv_format.py.
        Expected: separator ',', decimal '.', values 0.25 and 1500000.5 parsed exactly.
        """
        _, csv_format, numbers = self.read_numbers("LoBName,MissFactor\nA,0.25\nB,1500000.5\n")
        self.check_equal("separator", csv_format.separator, ",")
        self.check_equal("decimal", csv_format.decimal, ".")
        self.check_equal("values", numbers, [0.25, 1500000.5])

    def test_french_format(self):
        """[INP-002] French CSV (semicolon separator, comma decimal) is detected

        Purpose: French files (the format of the R example inputs) must be read without any
            declaration.
        Source: R tool input formats (French = semicolon separator and comma decimal); R
            example inputs/granularity1.
        Expected: separator ';', decimal ',', values 0,25 -> 0.25 and 13576540,85 -> 13576540.85.
        """
        _, csv_format, numbers = self.read_numbers("LoBName;MissFactor\nA;0,25\nB;13576540,85\n")
        self.check_equal("separator", csv_format.separator, ";")
        self.check_equal("decimal", csv_format.decimal, ",")
        self.check_equal("values", numbers, [0.25, 13576540.85])

    def test_german_format(self):
        """[INP-003] German CSV (semicolon separator, dot decimal) is detected

        Purpose: the third format accepted by the R tool must also be detected; the decimal
            mark cannot be deduced from the separator alone.
        Source: R tool input formats (German = semicolon separator and dot decimal).
        Expected: separator ';', decimal '.', values 0.25 and 0.5 parsed exactly.
        """
        _, csv_format, numbers = self.read_numbers("LoBName;MissFactor\nA;0.25\nB;0.5\n")
        self.check_equal("separator", csv_format.separator, ";")
        self.check_equal("decimal", csv_format.decimal, ".")
        self.check_equal("values", numbers, [0.25, 0.5])

    def test_tab_separator(self):
        """[INP-004] Tab-separated files (Excel copy-paste) are read

        Purpose: robustness to files saved as "text (tab delimited)" from Excel.
        Source: detection rule in multiline/inputs/csv_format.py.
        Expected: separator tab, decimal '.', values parsed.
        """
        _, csv_format, numbers = self.read_numbers("LoBName\tMissFactor\nA\t0.25\nB\t0\n")
        self.check_equal("separator", csv_format.separator, "\t")
        self.check_equal("values", numbers, [0.25, 0.0])

    def test_encodings_thousands_and_layout_noise(self):
        """[INP-005] BOM, Windows encoding, CRLF, blank lines and thousands separators are handled

        Purpose: files produced by Excel on Windows must be read whatever their encoding,
            line endings and number layout.
        Source: detection rule in multiline/inputs/csv_format.py.
        Expected: UTF-8 BOM and Windows-1252 accented LoB names read correctly; CRLF and blank
            lines ignored; "1 500 000,5" (spaces / non-breaking spaces) and "2'000'000" parsed.
        """
        text = "\ufeffLoBName;Loss\r\n\r\nRéassurance;1 500 000,5\r\nB;1\u00a0000,25\r\n"
        table, csv_format, numbers = self.read_numbers(text)
        self.check_equal("BOM removed from the header", list(table.columns), ["LoBName", "Loss"])
        self.check_equal("UTF-8 accented name", table.iloc[0, 0], "Réassurance")
        self.check_equal("values with thousands separators", numbers, [1500000.5, 1000.25])

        table, _, numbers = self.read_numbers("LoBName,Loss\nCrédit,2'000'000\n", name="cp.csv", encoding="cp1252")
        self.check_equal("Windows-1252 accented name", table.iloc[0, 0], "Crédit")
        self.check_equal("apostrophe thousands separator", numbers, [2000000.0])

    def test_decimals_only_in_first_column(self):
        """[INP-009] The decimal mark is detected even when only the first column has decimals

        Purpose: regression test of a defect found during the migration: the custom table has
            its decimals in the first column (Percentile) and integer losses elsewhere; the
            first column was ignored and a French file was read as decimal-dot.
        Source: Multiline_loss_custom.csv layout (Percentile;LoB1;LoB2...); test INP-010.
        Expected: decimal ',' detected; percentile 0,5 read as 0.5.
        """
        table, csv_format = read_csv_table(self.write("Percentile;Cargo\n0;200000\n0,5;1000000\n1;5000000\n"))
        self.check_equal("decimal", csv_format.decimal, ",")
        self.check_equal("percentile 0,5", parse_number(table.iloc[1, 0], csv_format.decimal), 0.5)

    def test_ambiguous_decimal_is_an_error(self):
        """[INP-006] A file mixing decimal marks is rejected instead of guessed

        Purpose: a wrong guess would silently multiply values by 1000; an ambiguous file must
            stop with a clear message.
        Source: detection rule in multiline/inputs/csv_format.py (rule 3).
        Expected: CsvFormatError mentioning the ambiguous decimal mark.
        """
        with self.assertRaises(CsvFormatError) as context:
            read_csv_table(self.write("LoBName;A;B\nX;0,5;0.5\n"))
        self.check_true("error names the decimal mark", "decimal" in str(context.exception), str(context.exception))

    def test_inconsistent_columns_is_an_error(self):
        """[INP-007] A file whose lines have different numbers of columns is rejected

        Purpose: a broken file must produce a clear message rather than misaligned values.
        Source: detection rule in multiline/inputs/csv_format.py (rule 2).
        Expected: CsvFormatError about the column separator; a file with no data line is
            also rejected.
        """
        with self.assertRaises(CsvFormatError) as context:
            read_csv_table(self.write("LoBName;MissFactor\nA;0;1\nB\n"))
        self.check_true("error names the separator", "separator" in str(context.exception), str(context.exception))
        with self.assertRaises(CsvFormatError):
            read_csv_table(self.write("LoBName;MissFactor\n", name="empty.csv"))
        self.check_true("header-only file rejected", True)

    def test_number_parsing_rejects_foreign_marks(self):
        """[INP-008] Numbers written with the other decimal mark are rejected cell by cell

        Purpose: in a decimal-comma file, a cell such as 1.5 is a typing error and must be
            reported, not read as 15 or 1.5.
        Source: parse_number in multiline/inputs/csv_format.py.
        Expected: ValueError for '1.5' with decimal ',', for '1,5' with decimal '.', and for an
            empty cell; scientific notation '5e+05' accepted with both marks.
        """
        for text, decimal in (("1.5", ","), ("1,5", "."), ("", ".")):
            with self.assertRaises(ValueError):
                parse_number(text, decimal)
            self.check_true(f"rejected {text!r} with decimal {decimal!r}", True)
        self.check_equal("scientific notation, decimal '.'", parse_number("5e+05", "."), 500000.0)
        self.check_equal("scientific notation, decimal ','", parse_number("5e+05", ","), 500000.0)


if __name__ == "__main__":
    unittest.main()
