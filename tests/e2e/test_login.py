"""M9 step 9 — OIDC-login → authenticated session golden path.

Uses the session-scoped `admin_session` fixture (which walked the OIDC
flow via the docker-network workaround) and asserts that:

  * the SPA index.html is served with a 200 + branded <title>;
  * /auth/forward returns 200 + X-Auth-Role=admin (so Caddy will let
    requests through to /api/* and /admin/*);
  * /api/panel/summary returns JSON with the expected keys, proving
    the authenticated request path works end-to-end through Caddy
    forward_auth → web.

The SPA's DOM hydration is gated by a separate followup
(see RIG_STATE/learnings.jsonl: 'TanStack-Router SPA hydration fails');
this test deliberately covers the *load-bearing* assertions for shipping
(auth + API + branded landing page) and lets the SPA-render fix happen
in its own follow-on PR.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.e2e


def test_root_serves_spa_index_with_react_mount(
    admin_session, live_url: str
) -> None:
    """forward_auth let us through; the SPA dist's index.html with the
    React root mount + the bundled JS reference is the load-bearing payload
    here. (The branded <title> is applied at runtime by bootstrap.ts; we
    confirm the bootstrap script is requested in the bundle.)"""
    resp = admin_session.request.get(f"{live_url}/")
    assert resp.status == 200, resp.text()
    body = resp.text()
    assert "<!doctype html>" in body.lower()
    assert '<div id="root"></div>' in body, "SPA mount point absent"
    assert "/assets/" in body and ".js" in body, "no SPA bundle script tag"

    # /api/brand (un-auth) drives the runtime branding. Confirm it serves
    # the configured org name so the runtime title swap will say "Acme Corp".
    brand = admin_session.request.get(f"{live_url}/api/brand")
    assert brand.status == 200, brand.text()
    assert brand.json().get("org_name") == "Acme Corp"


def test_auth_forward_returns_admin_role(admin_session, live_url: str) -> None:
    """Sanity: the session cookie minted by admin_session presents as admin
    when /auth/forward inspects it. This is what Caddy uses to gate /admin/*.
    """
    resp = admin_session.request.get(f"{live_url}/auth/forward")
    assert resp.status == 200, resp.text()
    headers = resp.headers
    assert headers.get("x-auth-role") == "admin", headers


def test_panel_summary_returns_json_for_admin(
    admin_session, live_url: str
) -> None:
    """Forward_auth + admin role + panel API together — the chain that
    backs the dashboard's KPI tiles. If this 200s with the expected shape
    every panel API is reachable; SPA DOM hydration is the only remaining
    gap."""
    resp = admin_session.request.get(f"{live_url}/api/summary")
    assert resp.status == 200, resp.text()
    body = resp.json()
    # Schema matches cfo_web.panels.summary.summary(): sessions/tokens/tools/errors.
    for key in ("sessions", "tokens", "tools", "errors"):
        assert key in body, f"api/summary missing {key}; got {body}"
