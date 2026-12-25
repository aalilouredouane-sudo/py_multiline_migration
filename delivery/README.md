# delivery

For the model owner: builds the zips delivered to the entities with the tool, for the PCs where
the packages cannot be installed from the internet (Windows, 64-bit).

| Zip | When | Content | Size |
|---|---|---|---|
| `multiline_packages_py3XX.zip` (one per Python version) | default: Python is installed, pip has no internet | `packages/`: the wheels of `tool/requirements.txt` and their dependencies, `versions.txt`, `README.txt` | ~60 MB |
| `multiline_portable_python_<version>.zip` | backup: no Python, or no right to install one | `python/`: the embeddable Python of python.org (a zip, no installer to run) with the packages installed, `versions.txt`, `README.txt` | ~75 MB |

Each zip holds a single folder: unzipped in the tool folder (the folder of `main.py`), it
adds `tool/packages/` or `tool/python/` and nothing else (both are ignored by git).

- `packages/`: when packages are missing, `main.py` installs them from this folder with
  `pip install --no-index --find-links packages -r requirements.txt` (no internet). A folder
  made for another Python version stops the run with the name of the right zip.
- `python/`: `python\python.exe main.py <inputs> <outputs> <type>`. Its `python3XX._pth` puts
  the standard library, `Lib\site-packages` and the tool folder (`..`) on the search path;
  nothing is installed on the PC and its Python, if any, is not changed.

## Build

Internet access and Python 3.11 or later with pip; the wheels are the Windows 64-bit ones
whatever the machine running the script.

```
python delivery/make_packages.py <outputs> packages                  # one zip per supported Python (3.11 to 3.15)
python delivery/make_packages.py <outputs> packages --python 3.12    # only the versions given
python delivery/make_packages.py <outputs> portable                  # latest 3.14 release of python.org
python delivery/make_packages.py <outputs> portable --python 3.14.11 # an exact release
```

An existing zip is never overwritten. `versions.txt` in each zip lists `requirements.txt`, the
files downloaded and their SHA-256. pip takes, for each Python version, the latest package
versions allowed by `requirements.txt` and published for that version: they may differ from one
Python version to another (Python 3.11: older numpy and scipy).

Build again when `requirements.txt` changes, when a new Python version is to be supported
(`SUPPORTED_PYTHONS`), or to take package fixes; the tool zip itself does not need them.

## Before sending

- Run `python -m unittest discover tests` (folder `tool`) in a Python holding the delivered
  package versions: the non-regression test checks the figures with them.
- Try each new zip once on a Windows PC of the company: unzip in the tool folder, run the
  example of `templates/README.md`. Company rules may block a program outside the
  usual folders (`python.exe` of the portable Python): the IT support can allow it.

## Tests

```
python -m unittest delivery/test_make_packages.py -v
```

PKG-01 to PKG-06, without download: versions, release listing, `._pth`, pip options, zips,
arguments. The offline installation by `main.py` is tested in `tool/tests/test_command_line.py`
(CLI-07, CLI-08).
