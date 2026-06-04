"""scripts/start-cfo-server.sh invariants — exists, executable, idempotent."""

import subprocess
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "start-cfo-server.sh"


def test_script_exists_and_is_executable():
    assert SCRIPT.is_file(), "scripts/start-cfo-server.sh must exist"
    mode = SCRIPT.stat().st_mode
    assert mode & 0o111, "scripts/start-cfo-server.sh must be executable"


def test_script_uses_docker_compose_up_wait():
    text = SCRIPT.read_text()
    assert "docker compose up" in text, "must invoke `docker compose up`"
    assert "--wait" in text or "-d" in text, "must run detached with --wait or -d"


@pytest.mark.integration
def test_script_is_idempotent_when_stack_is_healthy():
    """A second invocation when /healthz is already up returns 0 fast."""
    # Bring stack up (idempotent) so the next invocation hits the fast path.
    subprocess.run(["bash", str(SCRIPT)], check=True, cwd=REPO)
    # Second invocation should short-circuit on the healthz probe.
    t0 = time.perf_counter()
    res = subprocess.run(
        ["bash", str(SCRIPT)], cwd=REPO, capture_output=True, text=True, timeout=10
    )
    dur = time.perf_counter() - t0
    assert res.returncode == 0, f"idempotent invocation failed: {res.stderr}"
    assert dur < 2.0, f"idempotent invocation took {dur:.2f}s (>2s)"
    assert "already healthy" in res.stdout, (
        f"expected fast path; got stdout={res.stdout!r}"
    )
