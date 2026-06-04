"""M9.1 step 12 — integration test: state survives docker compose restart.

This is the load-bearing test for the entire milestone. Drives the actual
M9 retro symptom:

  1. Stack up against real Postgres.
  2. OIDC login → audit_log row appended (joins users.id).
  3. `docker compose restart web` — wipes the web container.
  4. OIDC login again → MUST NOT raise ForeignKeyViolation; the users row
     planted by the first login is still in Postgres.
  5. Second audit_log row appended joins cleanly to the persisted user.

Skipped unless RIG_E2E=1 AND CFO_DB_DSN is set (the gate that drives it).
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import httpx
import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent


pytestmark = [pytest.mark.integration]


def _stack_up() -> bool:
    return os.environ.get("RIG_E2E") == "1"


@pytest.fixture(scope="module")
def live_url() -> str:
    """Origin the OIDC flow uses end-to-end. PR #22's `CFO_OIDC_REDIRECT_URI`
    pins the host the browser sees (e.g. 192.168.1.188:7780). We probe the
    web container for that env var so the cookie jar follows one origin
    across the /auth/login/oidc → /authorize → /auth/callback hop."""
    port = os.environ.get("CFO_HOST_HTTP_PORT", "7780")
    out = subprocess.run(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "web",
            "sh",
            "-c",
            "echo -n ${CFO_OIDC_REDIRECT_URI}",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    redirect_uri = (out.stdout or "").strip()
    if redirect_uri:
        # http://<host>:<port>/auth/callback → http://<host>:<port>
        from urllib.parse import urlparse

        p = urlparse(redirect_uri)
        return f"{p.scheme}://{p.netloc}"
    return f"http://localhost:{port}"


def _wait_web_ready(url: str, timeout_s: float = 30.0) -> None:
    """Caddy serves /healthz directly (200 short-circuit), so it's NOT a
    web-readiness probe. Hit /api/brand (public unauth endpoint that DOES
    forward to web) until it returns 200."""
    deadline = time.monotonic() + timeout_s
    last_err: object | None = None
    while time.monotonic() < deadline:
        try:
            r = httpx.get(f"{url}/api/brand", timeout=2.0)
            if r.status_code == 200:
                return
            last_err = (r.status_code, r.text[:120])
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        time.sleep(0.5)
    raise AssertionError(
        f"/api/brand never returned 200 after {timeout_s}s; last_err={last_err!r}"
    )


def _pg_query(sql: str) -> str:
    """Run psql -t -A inside the postgres container; return stdout stripped."""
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
            "-t",
            "-A",
            "-c",
            sql,
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode != 0:
        raise RuntimeError(f"psql failed: {out.stderr!r}")
    return out.stdout.strip()


def _oidc_login(client: httpx.Client, live_url: str) -> None:
    """Walk the OIDC code flow host-side.

    PR #22 (the stack base) makes the OIDC issuer browser-reachable via Caddy
    at /oidc/* — so the /authorize redirect is on the same origin as the
    dashboard, and httpx can follow it directly without the docker-exec
    workaround the M3-era e2e suite needed.
    """
    # /auth/login/oidc sets the cfo_oidc_state cookie and 302s to the
    # issuer's /authorize endpoint. The issuer auto-approves and 302s back
    # to /auth/callback?code=&state= which validates state + mints
    # cfo_session. Let httpx follow the chain.
    r = client.get(
        f"{live_url}/auth/login/oidc",
        follow_redirects=True,
    )
    # Final response is whatever /auth/callback returns to follow_redirects
    # next — in our case the SPA root, then 200.
    assert r.status_code == 200, (r.status_code, r.text[:300])
    assert "cfo_session" in client.cookies, list(client.cookies.keys())


def _admin_action(client: httpx.Client, live_url: str) -> int:
    """Trigger an audit-log-writing admin mutation. Uses the brand admin PUT
    because it's an existing audited mutation. Returns the response status."""
    r = client.put(
        f"{live_url}/api/admin/brand",
        json={"org_name": "M9.1 Test"},
    )
    return r.status_code


@pytest.mark.skipif(not _stack_up(), reason="RIG_E2E=1 required for stack")
def test_oidc_login_survives_web_restart(live_url):
    """Two logins separated by `docker compose restart web` MUST both succeed
    and both append an audit_log row, with the same actor_user_id resolved
    from the persisted users row."""
    _wait_web_ready(live_url)

    # Confirm CFO_DB_DSN is wired through to the running container.
    dsn_check = subprocess.run(
        ["docker", "compose", "exec", "-T", "web", "sh", "-c", "echo $CFO_DB_DSN"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert (
        dsn_check.stdout.strip()
    ), "CFO_DB_DSN not set in the web container; pg-persistence is not under test"

    # ---- First login + admin action ----
    with httpx.Client() as client:
        _oidc_login(client, live_url)
        status1 = _admin_action(client, live_url)
        assert status1 == 200, f"first admin action failed: {status1}"

    # Confirm: users row + audit_log row present in Pg.
    user_count_before = int(_pg_query("SELECT COUNT(*) FROM users"))
    audit_count_before = int(_pg_query("SELECT COUNT(*) FROM audit_log"))
    assert user_count_before >= 1
    assert audit_count_before >= 1

    # ---- Restart the web container — wipes any InMemory state ----
    subprocess.run(
        ["docker", "compose", "restart", "web"],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    _wait_web_ready(live_url)

    # ---- Second login + admin action: MUST NOT FK-violate ----
    with httpx.Client() as client:
        _oidc_login(client, live_url)
        status2 = _admin_action(client, live_url)
        assert status2 == 200, (
            f"second admin action FK-violated after restart: {status2}; "
            "this is the M9 retro symptom — Pg user wiring is broken"
        )

    # Both audit rows present; users count did NOT grow (same actor_user_id).
    audit_count_after = int(_pg_query("SELECT COUNT(*) FROM audit_log"))
    user_count_after = int(_pg_query("SELECT COUNT(*) FROM users"))
    assert audit_count_after > audit_count_before, "no second audit_log row"
    assert user_count_after == user_count_before, (
        f"users grew from {user_count_before} to {user_count_after} — "
        "PgUserStore.find_by_subject didn't recognise the persisted row"
    )
