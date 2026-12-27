"""Module entrypoint so `python3 pocs/agent-firewall <cmd>` works directly."""

from __future__ import annotations

import sys
from pathlib import Path

_POC_DIR = str(Path(__file__).resolve().parent)
if _POC_DIR not in sys.path:
    sys.path.insert(0, _POC_DIR)

from cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
