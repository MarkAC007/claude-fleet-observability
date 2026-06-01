"""Playwright e2e suite — fixtures.

All tests under tests/e2e/ are marked `e2e` and skipped unless RIG_E2E=1.
The stack must already be up on http://localhost:${CFO_HOST_HTTP_PORT}
(default 7780) — gate-served via scripts/start-cfo-server.sh.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest


def pytest_collection_modifyitems(config, items):
    """Auto-skip every e2e-marked test unless RIG_E2E=1."""
    if os.environ.get("RIG_E2E") == "1":
        return
    skip = pytest.mark.skip(reason="RIG_E2E=1 not set; skipping Playwright e2e")
    for item in items:
        if "e2e" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def live_url() -> str:
    port = os.environ.get("CFO_HOST_HTTP_PORT", "7780")
    return f"http://localhost:{port}"


@pytest.fixture(scope="session")
def screenshots_dir() -> Path:
    """Where failing tests can dump screenshots for triage."""
    d = Path(__file__).resolve().parent / "_screenshots"
    d.mkdir(exist_ok=True)
    return d
