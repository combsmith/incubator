"""Module entrypoint so `python3 pocs/agent-firewall <cmd>` works directly."""

from __future__ import annotations

import sys

from cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
