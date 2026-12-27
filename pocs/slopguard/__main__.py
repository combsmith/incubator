"""Module entrypoint for `python3 pocs/slopguard`."""

from __future__ import annotations

import os
import sys
from pathlib import Path

if __name__ == "__main__":
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    deps_dir = os.environ.get("SLOPGUARD_DEPS_DIR")
    if deps_dir and Path(deps_dir).is_dir() and deps_dir not in sys.path:
        sys.path.insert(1, deps_dir)
    from cli import main

    raise SystemExit(main())
