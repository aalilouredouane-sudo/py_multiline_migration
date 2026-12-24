"""Generate the example input folders of the templates (templates/example_inputs).

    python validation/generators/generate_template_examples.py <new folder>

Writes, in <new folder> (which must not exist), the example given to the entities:

    current/             N input folder: 4 perils of 4 entities (fitted LoBs, custom LoBs, a
                         Negative Binomial frequency), its Run sheet pointing to ../previous
    previous/            N-1 input folder: the same perils with known changes (frequency, miss
                         factors, PML, threshold, scenarios, custom table, laws, correlations,
                         LoBs removed, added or renamed)
    known_changes.csv    the changes made, one row per change, and the step where the
                         year-on-year analysis shows them

The perils are taken from the sample folder of generate_sample_inputs.py (fixed seed) and the
N-1 folder is made by generate_previous_year_inputs.py: the example is the same at every call.
Copy the result into templates/example_inputs by hand after a review.
"""

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # validation/: folders of the repository
import paths  # noqa: E402,F401
from multiline.inputs.parameters import PARAMETERS_FILE, build_parameters_workbook, read_parameters_values  # noqa: E402
import generate_previous_year_inputs as previous_generator  # noqa: E402
import generate_sample_inputs as sample_generator  # noqa: E402

SEED = 20261224
PERILS = ("AXA France/Cyber", "AXA Mexico/Aviation", "AXA UK/Aviation", "AXA XL/Conflagration")
RUN_NAMES = {"previous": "example_previous", "current": "example_current"}


def generate(target):
    target = Path(target).resolve()
    if target.exists():
        raise SystemExit(f"{target} already exists: choose a new folder (nothing is overwritten).")
    with tempfile.TemporaryDirectory() as tmp:
        sample, selection = Path(tmp) / "sample", Path(tmp) / "selection"
        sample_generator.generate(sample, seed=SEED)
        run_values, rows = read_parameters_values(sample / PARAMETERS_FILE)
        rows = [row for row in rows if row["folder"] in PERILS]
        if len(rows) != len(PERILS):
            raise SystemExit(f"the sample folder does not hold every example peril: {PERILS}")
        for row in rows:
            shutil.copytree(sample / row["folder"], selection / row["folder"])
        build_parameters_workbook(selection / PARAMETERS_FILE, run_values, rows)
        previous_generator.generate(selection, target)
    for year, run_name in RUN_NAMES.items():
        run_values, rows = read_parameters_values(target / year / PARAMETERS_FILE)
        run_values["run_name"] = run_name
        build_parameters_workbook(target / year / PARAMETERS_FILE, run_values, rows)
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("target", type=Path, help="new folder (must not exist)")
    args = parser.parse_args(argv)
    print(f"example input folders: {generate(args.target)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
