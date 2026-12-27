"""Ensure pocs/agent-firewall modules are importable under both pytest and python -m pytest."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

POC_DIR = str(Path(__file__).resolve().parents[1])
if POC_DIR not in sys.path:
    sys.path.insert(0, POC_DIR)

_AMBIENT_GITHUB_VARS = (
    "GITHUB_ACTOR",
    "GITHUB_API_URL",
    "GITHUB_EVENT_NAME",
    "GITHUB_EVENT_PATH",
    "GITHUB_OUTPUT",
    "GITHUB_REPOSITORY",
    "GITHUB_RUN_ID",
    "GITHUB_STEP_SUMMARY",
    "GITHUB_TOKEN",
)


@pytest.fixture(autouse=True)
def _clear_ambient_github_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate tests from ambient GitHub Actions runner environment variables."""
    for key in _AMBIENT_GITHUB_VARS:
        if key in os.environ:
            monkeypatch.delenv(key, raising=False)
