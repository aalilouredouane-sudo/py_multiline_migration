"""Tests of make_packages.py (no download: the parts that do not need the internet).

    PKG-01  Python versions: 3.14 and 3.14.11 accepted, anything else refused; zip name py314
    PKG-02  latest patch releases read in the python.org listing, newest first, other versions ignored
    PKG-03  python3XX._pth of the portable Python: standard library, its folder, site-packages, the tool
            folder (..) and import site
    PKG-04  pip options: Windows 64-bit CPython wheels of the given version, binaries only
    PKG-05  a zip holds only its top folder (unzipped in the tool folder, it adds nothing else); the text
            files have Windows line endings; an existing zip is never overwritten
    PKG-06  the arguments: default versions, one version for the portable Python, wrong version refused

Run from the repository folder:
    python -m unittest delivery/test_make_packages.py -v
"""

import io
import shutil
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import make_packages as delivery  # noqa: E402

LISTING = """<a href="2.0.1/">2.0.1/</a> <a href="3.13.9/">3.13.9/</a> <a href="3.14.2/">3.14.2/</a>
<a href="3.14.10/">3.14.10/</a> <a href="3.14.9/">3.14.9/</a> <a href="3.1.4/">3.1.4/</a>
<a href="3.14.11/">3.14.11/</a> <a href="3.15.0/">3.15.0/</a>"""


class MakePackages(unittest.TestCase):
    def test_pkg01_versions(self):
        self.assertEqual(delivery.minor_version("3.14"), "3.14")
        self.assertEqual(delivery.minor_version(" 3.14.11 "), "3.14")
        for wrong in ("2.7", "3", "3.14.1.2", "python3.14", ""):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                delivery.minor_version(wrong)
        self.assertEqual(delivery.zip_tag("3.14"), "py314")
        self.assertEqual(delivery.embeddable_url("3.14.11"),
                         "https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip")

    def test_pkg02_releases_in_listing(self):
        self.assertEqual(delivery.releases_in_listing(LISTING, "3.14"), ["3.14.11", "3.14.10", "3.14.9", "3.14.2"])
        self.assertEqual(delivery.releases_in_listing(LISTING, "3.1"), ["3.1.4"])
        self.assertEqual(delivery.releases_in_listing(LISTING, "3.16"), [])

    def test_pkg03_pth(self):
        self.assertEqual(delivery.pth_lines("3.14"),
                         ["python314.zip", ".", r"Lib\site-packages", "..", "import site"])

    def test_pkg04_pip_options(self):
        options = delivery.binary_options("3.12")
        self.assertIn("--only-binary=:all:", options)
        self.assertEqual(options[options.index("--platform") + 1], "win_amd64")
        self.assertEqual(options[options.index("--python-version") + 1], "3.12")
        self.assertEqual(options[options.index("--implementation") + 1], "cp")

    def test_pkg05_zip(self):
        work = Path(tempfile.mkdtemp())
        try:
            folder = work / "packages"
            (folder / "sub").mkdir(parents=True)
            delivery.write_text(folder / "README.txt", "line 1\nline 2\n")
            (folder / "sub" / "a.whl").write_bytes(b"wheel")
            path = delivery.new_zip_path(work, "test.zip")
            delivery.write_zip(path, folder)
            with zipfile.ZipFile(path) as archive:
                self.assertEqual(sorted(archive.namelist()), ["packages/README.txt", "packages/sub/a.whl"])
                self.assertEqual(archive.read("packages/README.txt"), b"line 1\r\nline 2\r\n")
            with self.assertRaises(FileExistsError):
                delivery.new_zip_path(work, "test.zip")
        finally:
            shutil.rmtree(work)

    def test_pkg06_arguments(self):
        options = delivery.parse_arguments(["out", "packages"])
        self.assertEqual(options.python, list(delivery.SUPPORTED_PYTHONS))
        self.assertTrue(options.outputs.is_absolute())
        self.assertEqual(delivery.parse_arguments(["out", "packages", "--python", "3.12.4", "3.14"]).python,
                         ["3.12", "3.14"])
        self.assertEqual(delivery.parse_arguments(["out", "portable"]).python, [delivery.DEFAULT_PORTABLE_PYTHON])
        self.assertEqual(delivery.parse_arguments(["out", "portable", "--python", "3.14.11"]).python, ["3.14.11"])
        for wrong in (["out", "portable", "--python", "3.13", "3.14"], ["out", "packages", "--python", "3,14"],
                      ["out", "wheels"], ["out"]):
            with self.subTest(wrong=wrong), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                delivery.parse_arguments(wrong)


if __name__ == "__main__":
    unittest.main()
