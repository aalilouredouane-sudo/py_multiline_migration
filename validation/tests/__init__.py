"""Traceable tests of the tool (see validation/docs/testing.md)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import paths  # noqa: E402,F401  (tool and validation folders on sys.path)
