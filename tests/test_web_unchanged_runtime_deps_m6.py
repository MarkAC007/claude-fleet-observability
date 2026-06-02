"""M6 step 23 — web runtime deps + Dockerfile glob discipline regression.

Anti: web/requirements.txt is NOT byte-identical to M5.
Anti: web Dockerfile enumerates per-module COPYs instead of `COPY *.py …`
(memory:followup).
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest


REPO = Path(__file__).resolve().parent.parent
REQ = REPO / "web" / "requirements.txt"
DOCKERFILE = REPO / "web" / "Dockerfile"

M5_BRANCH = "rig/claude-fleet-observability-m5-skills-governance-"


def test_requirements_byte_identical_to_m5():
    # The M5 branch was deleted post-merge; the anti runs only when the ref
    # is still resolvable. The structural successor — byte-equality against
    # origin/main — lives in tests/test_documentation_open_source_antis.py.
    rev = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", M5_BRANCH],
        capture_output=True,
        text=True,
        cwd=str(REPO),
    )
    if rev.returncode != 0:
        pytest.skip(f"{M5_BRANCH} no longer in this clone — see the origin/main byte-equality anti")
    r = subprocess.run(
        ["git", "show", f"{M5_BRANCH}:web/requirements.txt"],
        capture_output=True,
        text=True,
        cwd=str(REPO),
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout == REQ.read_text(), (
        "web/requirements.txt MUST be byte-identical to M5 — M6 introduces "
        "zero new server-side runtime deps"
    )


def test_dockerfile_uses_glob_copy_for_modules():
    # Find every COPY line that targets /app/cfo_web/ at the destination.
    pattern = re.compile(r"^COPY\s+(.+?)\s+/app/cfo_web/?[^\s]*$", re.MULTILINE)
    for line in DOCKERFILE.read_text().splitlines():
        if line.startswith("COPY ") and "/app/cfo_web/" in line:
            # Must use a glob (`*.py`), not enumerate individual files.
            m = pattern.search(line)
            if m:
                srcs = m.group(1)
                # Reject any space-separated list of multiple .py files.
                # (Single file with .py is also wrong — should be glob.)
                py_files = [s for s in srcs.split() if s.endswith(".py")]
                if py_files:
                    assert any("*" in s for s in py_files), (
                        f"Dockerfile enumerates py files instead of glob: {line!r}"
                    )


def test_dockerfile_does_not_bind_docker_socket():
    """memory:architecture — no docker-socket bind into web container."""
    text = DOCKERFILE.read_text()
    assert "/var/run/docker.sock" not in text, (
        "Dockerfile must not bind /var/run/docker.sock"
    )
