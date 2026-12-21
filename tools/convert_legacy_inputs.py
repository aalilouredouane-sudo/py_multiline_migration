"""Convert a legacy input folder (R tool format) to the current input format.

Usage:
    python tools/convert_legacy_inputs.py <legacy_inputs_folder> <new_inputs_folder>

The legacy folder is not modified. The new folder must not exist or be empty.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from multiline.legacy import ConversionError, convert_legacy_inputs  # noqa: E402

if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    try:
        for line in convert_legacy_inputs(Path(sys.argv[1]), Path(sys.argv[2])):
            print(line)
    except ConversionError as error:
        sys.exit(f"ERROR: {error}")
