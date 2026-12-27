"""Module entrypoint so `python3 pocs/agent-firewall <cmd>` works directly."""

from __future__ import annotations

import os
import sys
from pathlib import Path

_POC_DIR = str(Path(__file__).resolve().parent)
if _POC_DIR not in sys.path:
    sys.path.insert(0, _POC_DIR)
if _deps_dir := os.environ.get("AF_DEPS_DIR", "").strip():
    if Path(_deps_dir).is_dir() and _deps_dir not in sys.path:
        sys.path.insert(0, _deps_dir)

from cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
