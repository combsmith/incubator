"""Ensure pocs/agent-firewall modules are importable under both pytest and python -m pytest."""

from __future__ import annotations

import sys
from pathlib import Path

POC_DIR = str(Path(__file__).resolve().parents[1])
if POC_DIR not in sys.path:
    sys.path.insert(0, POC_DIR)
