"""End-to-end install.sh bootstrap-admin against the live compose stack.

Reproduces codex M9 PR #21 major finding #2 — and the fix.

Flow:
  1. Bring the stack up with CFO_FIRST_RUN=1 in the environment so the web
     container starts with the first-run gate open.
  2. Run `bash install.sh bootstrap-admin alice@example.com` from the repo
     root with CFO_BOOTSTRAP_URL pointing at the live stack.
  3. Assert exit 0 and `ONE_TIME_CODE=<16-base32>` on stdout.
  4. Assert exactly one `users` row with the bootstrap email + role=admin via
     `docker compose exec postgres psql`.
  5. Assert one audit row with action='bootstrap_init' and one with
     action='bootstrap_admin'. Assert neither audit row contains the minted
     one-time code anywhere in its JSON columns.
  6. Re-running the bootstrap MUST refuse with exit non-zero (one-shot
     semantics survive the second invocation).

Marked @pytest.mark.integration — runs only with `pytest -m integration`.
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parent.parent
BASE = os.environ.get("CFO_PUBLIC_BASE_URL", "http://localhost:7780")
CODE_RE = re.compile(r"^ONE_TIME_CODE=([A-Z2-7]{16})$", re.MULTILINE)


def _wait_healthz(timeout_s: int = 60) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            r = httpx.get(f"{BASE}/healthz", timeout=2.0)
            if r.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(1.5)
    raise RuntimeError(f"healthz did not come up within {timeout_s}s")


def _exec_psql(sql: str) -> str:
    out = subprocess.run(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "postgres",
            "psql",
            "-U",
            "cfo",
            "-d",
            "cfo",
            "-At",
            "-c",
            sql,
        ],
        capture_output=True,
        text=True,
        cwd=REPO,
        check=False,
    )
    return out.stdout.strip()


@pytest.fixture(scope="module", autouse=True)
def stack_up():
    env = os.environ.copy()
    env["CFO_FIRST_RUN"] = "1"
    # Force-recreate the web container so it picks up CFO_FIRST_RUN even when
    # an earlier dev run left the stack up without it.
    subprocess.run(
        ["docker", "compose", "up", "-d", "--wait", "--force-recreate", "web"],
        cwd=REPO,
        env=env,
        check=True,
    )
    # Caddy caches web's container IP at first DNS resolution; force-recreate
    # gives web a new IP and Caddy returns 502 until restarted. Mirror what
    # install.sh main does after the force-recreate.
    subprocess.run(
        ["docker", "compose", "restart", "caddy"],
        cwd=REPO,
        check=True,
    )
    time.sleep(2)
    _wait_healthz()
    # Truncate users + audit_log so the test starts from a known-empty bootstrap
    # state on every run.
    _exec_psql("TRUNCATE TABLE users RESTART IDENTITY CASCADE;")
    _exec_psql("TRUNCATE TABLE audit_log RESTART IDENTITY CASCADE;")


def test_install_sh_bootstrap_admin_against_live_stack() -> None:
    install = REPO / "install.sh"
    env = {**os.environ, "CFO_BOOTSTRAP_URL": f"{BASE}/api/admin/bootstrap"}
    result = subprocess.run(
        ["bash", str(install), "bootstrap-admin", "alice@example.com"],
        capture_output=True,
        text=True,
        env=env,
        cwd=REPO,
        timeout=30,
    )
    assert result.returncode == 0, (
        f"bootstrap-admin failed against live stack; "
        f"stdout={result.stdout!r} stderr={result.stderr!r}"
    )
    match = CODE_RE.search(result.stdout)
    assert match, f"no ONE_TIME_CODE line in stdout: {result.stdout!r}"
    code = match.group(1)

    # The users row landed.
    row = _exec_psql("SELECT email, role FROM users WHERE email='alice@example.com';")
    assert row == "alice@example.com|admin", (
        f"expected exactly one admin user 'alice@example.com', got {row!r}"
    )

    # Exactly one bootstrap_admin audit row and one bootstrap_init audit row.
    counts = _exec_psql(
        "SELECT action, COUNT(*) FROM audit_log "
        "WHERE action IN ('bootstrap_admin','bootstrap_init') "
        "GROUP BY action ORDER BY action;"
    )
    lines = counts.splitlines()
    assert "bootstrap_admin|1" in lines, f"audit counts: {counts!r}"
    assert "bootstrap_init|1" in lines, f"audit counts: {counts!r}"

    # Neither audit row leaks the minted code.
    leaked = _exec_psql(
        f"SELECT COUNT(*) FROM audit_log "
        f"WHERE (before_json::text LIKE '%{code}%' "
        f"   OR after_json::text  LIKE '%{code}%');"
    )
    assert leaked == "0", f"one-time code leaked into audit_log: count={leaked}"


def test_second_bootstrap_refused_after_consume() -> None:
    install = REPO / "install.sh"
    env = {**os.environ, "CFO_BOOTSTRAP_URL": f"{BASE}/api/admin/bootstrap"}
    result = subprocess.run(
        ["bash", str(install), "bootstrap-admin", "second@example.com"],
        capture_output=True,
        text=True,
        env=env,
        cwd=REPO,
        timeout=30,
    )
    assert result.returncode != 0, (
        "second bootstrap-admin should have refused after consume; "
        f"stdout={result.stdout!r}"
    )
    combined = result.stdout + result.stderr
    assert "403" in combined or "already" in combined.lower(), combined
