"""Pytest config: put `web/` and `mock-oidc/` on sys.path so unit tests can
import the in-container packages directly (no docker-build needed for unit tests).
Integration tests still use the live compose stack."""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

for d in (REPO / "web", REPO / "mock-oidc", REPO / "bin" / "cc-agent", REPO):
    p = str(d)
    if p not in sys.path:
        sys.path.insert(0, p)
