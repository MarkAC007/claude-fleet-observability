"""M6 step 23 — Dockerfile glob discipline regression.

Anti: web Dockerfile enumerates per-module COPYs instead of `COPY *.py …`
(memory:followup).

The companion byte-equality-against-M5-branch anti was removed when M5+M6
shipped — Dependabot bumps and intentional dep additions need to flow
through without tripping a milestone-era SHA pin.
"""

from __future__ import annotations

import re
from pathlib import Path


REPO = Path(__file__).resolve().parent.parent
DOCKERFILE = REPO / "web" / "Dockerfile"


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
