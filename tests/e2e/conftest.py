"""Playwright e2e suite — fixtures.

All tests under tests/e2e/ are marked `e2e` and skipped unless RIG_E2E=1.
The stack must already be up on http://localhost:${CFO_HOST_HTTP_PORT}
(default 7780) — gate-served via scripts/start-cfo-server.sh.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent.parent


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


def _seed_pg_user_for_admin() -> None:
    """Insert a users row matching the InMemoryUserStore's assignment so
    PgAuditLogStore's actor_user_id FK is satisfied. Idempotent."""
    sql = (
        "INSERT INTO users (id, oidc_subject, account_uuid, email, email_normalized, "
        "display_name, role) VALUES (1, 'oauth-user-1', 'acc_01H2X3Y4Z', "
        "'alice@example.com', 'alice@example.com', 'Alice', 'admin') "
        "ON CONFLICT (id) DO NOTHING; "
        "SELECT setval('users_id_seq', GREATEST((SELECT MAX(id) FROM users), 1));"
    )
    out = subprocess.run(
        [
            "docker", "compose", "exec", "-T",
            "postgres", "psql", "-U", "cfo", "-d", "cfo", "-c", sql,
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode != 0:
        raise RuntimeError(
            f"failed to seed pg user: stdout={out.stdout!r} stderr={out.stderr!r}"
        )


def _docker_exec_authorize(authorize_url: str) -> str:
    """Resolve a mock-oidc:8080/authorize redirect from inside the compose
    network. Returns the Location header (= /auth/callback?code=...&state=...).

    Mirrors the existing M3 e2e_oidc_login workaround: mock-oidc is not
    exposed on the host network, so the host-running test driver
    (httpx / Playwright) cannot follow the redirect directly. Running
    httpx INSIDE the web container reaches mock-oidc over the docker
    DNS alias.
    """
    py = (
        "import httpx,sys;"
        f"r=httpx.get({authorize_url!r},follow_redirects=False);"
        "sys.stdout.write(r.headers.get('location',''))"
    )
    out = subprocess.run(
        ["docker", "compose", "exec", "-T", "web", "python", "-c", py],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode != 0:
        raise RuntimeError(
            f"docker exec authorize failed: stdout={out.stdout!r} stderr={out.stderr!r}"
        )
    loc = out.stdout.strip()
    if not loc.startswith("http://localhost"):
        raise RuntimeError(f"authorize redirect missing callback: {loc!r}")
    return loc


@pytest.fixture(scope="session")
def admin_session(live_url: str):
    """Pre-baked Playwright BrowserContext logged in as the first mock-oidc user.

    Walks the full OIDC flow once: gets the state cookie via /auth/login/oidc,
    follows the /authorize redirect through the docker network, navigates to
    the resulting /auth/callback URL with the state cookie present, and yields
    a BrowserContext that already carries cfo_session.

    The mock-oidc user is configured in compose.yaml as
    `alice@example.com` with role=admin (groups: ["admins"]).
    """
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(base_url=live_url)
        ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=live_url)
        try:
            # 1. /auth/login/oidc — fetch without following redirects so the
            #    chromium DNS layer never tries to resolve mock-oidc. The
            #    response Set-Cookie lands in the context's cookie jar
            #    automatically; the Location is the /authorize URL we need.
            resp = ctx.request.get(
                f"{live_url}/auth/login/oidc", max_redirects=0
            )
            assert resp.status in (302, 307), resp.text()
            location = resp.headers.get("location", "")
            assert location.startswith("http://mock-oidc:8080/authorize"), location

            # 2. Follow the /authorize redirect via docker exec — mock-oidc
            #    is only reachable on the compose network. The response
            #    Location is /auth/callback?code=...&state=... on the cfo
            #    origin, so the browser CAN navigate to it.
            callback_url = _docker_exec_authorize(location)

            # 3. Now navigate Playwright to the callback. The cfo_oidc_state
            #    cookie is already in the ctx cookie jar from step 1, so
            #    /auth/callback validates state + mints cfo_session.
            page = ctx.new_page()
            page.goto(callback_url, wait_until="networkidle")
            cookies = ctx.cookies(live_url)
            assert any(c["name"] == "cfo_session" for c in cookies), (
                f"cfo_session not set after login flow; cookies={cookies}"
            )
            page.close()

            # Seed a matching users row in Postgres so audit_log writes
            # (which go to PgAuditLogStore when CFO_DB_DSN is set) don't hit
            # the actor_user_id FK constraint. The OIDC callback path writes
            # to InMemoryUserStore (PgUserStore is unimplemented — see
            # M9 followup learning); the Pg row here just satisfies the FK.
            _seed_pg_user_for_admin()

            yield ctx
        finally:
            ctx.close()
            browser.close()
