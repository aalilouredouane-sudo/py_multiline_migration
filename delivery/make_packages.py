"""Build the packages delivered to the entities with the tool (Windows, 64-bit).

Two deliveries, both built from tool/requirements.txt (numpy, scipy, pandas, openpyxl and what
they need):

packages  (default delivery: Python is installed on the entity PC, but pip cannot reach the internet)
    multiline_packages_py3XX.zip, one per Python version, holding packages/ with the wheels.
    Unzipped in the tool folder, main.py installs them without internet at the first run.

portable  (backup: no Python on the PC, or no right to install one)
    multiline_portable_python_<version>.zip, holding python/: the embeddable Python of python.org
    (a zip, no installer to run) with the packages already installed. Unzipped in the tool folder:
        python\\python.exe main.py <inputs> <outputs> <type>

Usage (internet access needed; Python 3.11 or later with pip):
    python delivery/make_packages.py <outputs> packages [--python 3.12 3.14]
    python delivery/make_packages.py <outputs> portable [--python 3.14]

<outputs>: folder of the zips (created if needed). An existing zip is never overwritten.
packages : --python gives the Python versions (default: every supported version, one zip each).
portable : --python gives the Python version (default 3.14; the latest patch release of
           python.org is taken) or an exact release (3.14.11).
"""

import argparse
import hashlib
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[1]
REQUIREMENTS = REPO_DIR / "tool" / "requirements.txt"

SUPPORTED_PYTHONS = ("3.11", "3.12", "3.13", "3.14", "3.15")   # tool/main.py: MINIMUM_PYTHON = 3.11
DEFAULT_PORTABLE_PYTHON = "3.14"
PLATFORM = "win_amd64"
PYTHON_FTP = "https://www.python.org/ftp/python/"
PACKAGES_DIR = "packages"           # tool/main.py: OFFLINE_PACKAGES_DIR
PORTABLE_DIR = "python"
MANIFEST_FILE = "versions.txt"
README_FILE = "README.txt"
DOWNLOAD_ATTEMPTS = 3

PACKAGES_README = """Packages of the Multiline tool for Python {minor} (Windows, 64-bit)

Unzip this file in the tool folder (the folder of main.py): it creates the folder "packages".
At the next run, main.py installs the missing packages from it, without internet:
    python main.py <inputs> <outputs> <type>
The folder only works with Python {minor} (python --version). Once installed, it may be deleted.
"""

PORTABLE_README = """Portable Python {version} for the Multiline tool (Windows, 64-bit)

Unzip this file in the tool folder (the folder of main.py): it creates the folder "python",
with Python and the packages of the tool already installed. Nothing to install, no rights needed.
Run the tool from a command prompt in the tool folder:
    python\\python.exe main.py <inputs> <outputs> <type>
This Python only serves the tool: it does not change the Python of the PC, if any.
"""


# ---------------------------------------------------------------------------------------------
# Versions
# ---------------------------------------------------------------------------------------------

def minor_version(version):
    """'3.14' from '3.14' or '3.14.11'; ValueError on anything else."""
    match = re.fullmatch(r"(3\.\d+)(\.\d+)?", version.strip())
    if not match:
        raise ValueError(f"not a Python version: {version!r} (expected 3.14 or 3.14.11)")
    return match.group(1)


def zip_tag(minor):
    """'py314' for '3.14' (name of the packages zip; tool/main.py builds the same name)."""
    return "py" + minor.replace(".", "")


def releases_in_listing(listing, minor):
    """Patch releases of minor in the python.org FTP listing, newest first: ['3.14.11', '3.14.10', ...]."""
    found = set(re.findall(rf'href="({re.escape(minor)}\.\d+)/"', listing))
    return sorted(found, key=lambda version: [int(part) for part in version.split(".")], reverse=True)


def ssl_context():
    """Certificates of certifi (those pip uses) when available: a Python may have no root
    certificates of its own, and pip works there while urllib would not."""
    for module in ("certifi", "pip._vendor.certifi"):
        try:
            return ssl.create_default_context(cafile=__import__(module, fromlist=["where"]).where())
        except (ImportError, OSError):
            continue
    return ssl.create_default_context()


def open_url(url, method="GET", timeout=60):
    return urllib.request.urlopen(urllib.request.Request(url, method=method), timeout=timeout, context=ssl_context())


def embeddable_url(version):
    return f"{PYTHON_FTP}{version}/python-{version}-embed-amd64.zip"


def url_exists(url):
    try:
        with open_url(url, method="HEAD", timeout=30) as response:
            return response.status == 200
    except urllib.error.URLError:
        return False


def latest_embeddable(minor):
    """Latest patch release of minor with an embeddable zip (a release folder may exist before its files)."""
    with open_url(PYTHON_FTP) as response:
        listing = response.read().decode("utf-8", "replace")
    for version in releases_in_listing(listing, minor):
        if url_exists(embeddable_url(version)):
            return version
    raise RuntimeError(f"no embeddable Python {minor} found on {PYTHON_FTP}")


# ---------------------------------------------------------------------------------------------
# Wheels
# ---------------------------------------------------------------------------------------------

def binary_options(minor):
    """pip options selecting the Windows 64-bit wheels of Python minor, whatever the machine running pip."""
    return ["--only-binary=:all:", "--platform", PLATFORM, "--python-version", minor, "--implementation", "cp"]


def run_pip(arguments):
    command = [sys.executable, "-m", "pip", "--disable-pip-version-check", *arguments]
    for attempt in range(1, DOWNLOAD_ATTEMPTS + 1):
        if subprocess.call(command) == 0:
            return
        print(f"pip failed (attempt {attempt}/{DOWNLOAD_ATTEMPTS})")
    raise RuntimeError(f"pip failed: {' '.join(command)}")


def download_wheels(minor, folder):
    """Wheels of requirements.txt and their dependencies for Python minor, Windows 64-bit."""
    folder.mkdir(parents=True, exist_ok=True)
    run_pip(["download", "--quiet", *binary_options(minor), "-r", str(REQUIREMENTS), "-d", str(folder)])
    wheels = sorted(folder.glob("*.whl"))
    if not wheels:
        raise RuntimeError(f"no wheel downloaded for Python {minor}")
    return wheels


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def manifest(title, files):
    """Text of versions.txt: what the zip holds, with the SHA-256 of each downloaded file."""
    lines = [title, f"Built on {datetime.now():%Y-%m-%d %H:%M} from tool/requirements.txt:"]
    lines += [f"    {line}" for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines() if line.strip()]
    lines += ["", "Files (SHA-256):"] + [f"    {path.name}  {sha256(path)}" for path in files]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------------------------
# Portable Python
# ---------------------------------------------------------------------------------------------

def pth_lines(minor):
    """python3XX._pth of the portable Python: the standard library, its folder, the packages, the
    tool folder (python/ is unzipped in it) and the site module (.pth files of the packages)."""
    tag = minor.replace(".", "")
    return [f"python{tag}.zip", ".", r"Lib\site-packages", "..", "import site"]


def build_portable_folder(version, work):
    """work/python: embeddable Python + packages. Returns (folder, [downloaded files])."""
    minor = minor_version(version)
    archive = work / f"python-{version}-embed-amd64.zip"
    print(f"Downloading {embeddable_url(version)}")
    with open_url(embeddable_url(version), timeout=300) as response, open(archive, "wb") as handle:
        shutil.copyfileobj(response, handle)
    folder = work / PORTABLE_DIR
    with zipfile.ZipFile(archive) as embeddable:
        embeddable.extractall(folder)
    pth = folder / f"python{minor.replace('.', '')}._pth"
    if not pth.is_file():
        raise RuntimeError(f"{pth.name} not found in the embeddable Python {version}")
    pth.write_text("\r\n".join(pth_lines(minor)) + "\r\n", encoding="utf-8")

    wheels = download_wheels(minor, work / "wheels")
    site_packages = folder / "Lib" / "site-packages"
    run_pip(["install", "--quiet", "--no-index", "--find-links", str(work / "wheels"), "--target",
             str(site_packages), "--no-compile", *binary_options(minor), "-r", str(REQUIREMENTS)])
    for scripts in ("bin", "Scripts"):      # command-line launchers of the packages: not used by the tool
        if (site_packages / scripts).is_dir():
            shutil.rmtree(site_packages / scripts)
    return folder, [archive, *wheels]


# ---------------------------------------------------------------------------------------------
# Zips
# ---------------------------------------------------------------------------------------------

def write_text(path, text):
    """Text file with Windows line endings (read with Notepad)."""
    path.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))


def write_zip(path, folder):
    """Zip folder, kept as the only top folder of the zip: unzipped in the tool folder, it adds
    this folder and nothing else."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for file in sorted(folder.rglob("*")):
            if file.is_file():
                archive.write(file, file.relative_to(folder.parent).as_posix())


def new_zip_path(outputs, name):
    path = outputs / name
    if path.exists():
        raise FileExistsError(f"{path} exists: move it or choose another output folder")
    return path


def make_packages(outputs, minors):
    paths = []
    for minor in minors:
        path = new_zip_path(outputs, f"multiline_packages_{zip_tag(minor)}.zip")
        with tempfile.TemporaryDirectory(dir=outputs) as work:
            folder = Path(work) / PACKAGES_DIR
            wheels = download_wheels(minor, folder)
            write_text(folder / MANIFEST_FILE, manifest(f"Packages of the Multiline tool for Python {minor}, {PLATFORM}",
                                                        wheels))
            write_text(folder / README_FILE, PACKAGES_README.format(minor=minor))
            write_zip(path, folder)
        print(f"Written: {path} ({len(wheels)} wheels)")
        paths.append(path)
    return paths


def make_portable(outputs, version):
    version = version if version.count(".") == 2 else latest_embeddable(minor_version(version))
    path = new_zip_path(outputs, f"multiline_portable_python_{version}.zip")
    with tempfile.TemporaryDirectory(dir=outputs) as work:
        folder, downloaded = build_portable_folder(version, Path(work))
        write_text(folder / MANIFEST_FILE, manifest(f"Portable Python {version} of the Multiline tool, {PLATFORM}",
                                                    downloaded))
        write_text(folder / README_FILE, PORTABLE_README.format(version=version))
        write_zip(path, folder)
    print(f"Written: {path}")
    return path


def parse_arguments(arguments):
    parser = argparse.ArgumentParser(prog="python delivery/make_packages.py",
                                     description="Build the packages delivered to the entities (Windows, 64-bit).")
    parser.add_argument("outputs", help="folder of the zips (created if needed)")
    parser.add_argument("delivery", choices=("packages", "portable"),
                        help="packages: one zip of wheels per Python version; portable: Python with the packages")
    parser.add_argument("--python", nargs="+",
                        help=f"packages: Python versions (default {' '.join(SUPPORTED_PYTHONS)}); "
                             f"portable: one version (default {DEFAULT_PORTABLE_PYTHON}, latest patch release)")
    options = parser.parse_args(arguments)
    try:
        if options.delivery == "packages":
            options.python = [minor_version(version) for version in options.python or SUPPORTED_PYTHONS]
        else:
            options.python = options.python or [DEFAULT_PORTABLE_PYTHON]
            if len(options.python) != 1:
                parser.error("portable: give one Python version")
            minor_version(options.python[0])
    except ValueError as error:
        parser.error(str(error))
    options.outputs = Path(options.outputs).expanduser().resolve()
    return options


if __name__ == "__main__":
    options = parse_arguments(sys.argv[1:])
    options.outputs.mkdir(parents=True, exist_ok=True)
    if options.delivery == "packages":
        make_packages(options.outputs, options.python)
    else:
        make_portable(options.outputs, options.python[0])
