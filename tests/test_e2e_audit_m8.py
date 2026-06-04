"""M8 step 20 — integration smoke against the live compose stack.

Gated `@pytest.mark.integration` so unit runs skip via
`pytest -m "not integration"`.

What this exercises against the running stack at http://localhost:7780:
  - /healthz responds 200 (the stack is up).
  - /api/audit-log is registered and admin-gated (anonymous probe
    returns 403 because Caddy doesn't supply X-Auth-Role for an
    unauthenticated request, and our endpoint defaults to viewer → 403).
  - /api/audit-log?format=csv ditto — the gate runs before format
    branching.
  - DELETE on /api/audit-log returns 405 (forbidden retention surface).

The full audit-row roundtrip is covered by the unit suite
(test_api_users_role_change.py + test_audit_coverage_m8.py) — running
a real OIDC session through Caddy here would add no signal a unit test
can't already cover.
"""

from __future__ import annotations

import os

import httpx
import pytest


BASE = os.environ.get("CFO_E2E_BASE", "http://localhost:7780")


@pytest.mark.integration
def test_healthz_responds():
    r = httpx.get(f"{BASE}/healthz", timeout=5.0)
    assert r.status_code == 200


@pytest.mark.integration
def test_audit_log_route_registered():
    r = httpx.get(f"{BASE}/api/audit-log", timeout=5.0)
    # 403 = gate ran (admin-only); 401 acceptable if Caddy bounces first.
    # 404 would mean the route isn't wired at all — fail loud.
    assert r.status_code in (401, 403), r.status_code


@pytest.mark.integration
def test_audit_log_csv_route_registered():
    r = httpx.get(f"{BASE}/api/audit-log?format=csv", timeout=5.0)
    assert r.status_code in (401, 403), r.status_code


@pytest.mark.integration
def test_audit_log_delete_is_not_allowed():
    r = httpx.request("DELETE", f"{BASE}/api/audit-log", timeout=5.0)
    # Either 404 (no route), 405 (method not allowed), or 401/403 (gate
    # ran first) — anything but 200/204.
    assert r.status_code in (401, 403, 404, 405), r.status_code


@pytest.mark.integration
def test_users_role_route_registered():
    r = httpx.request(
        "PATCH", f"{BASE}/api/users/1/role", json={"role": "admin"}, timeout=5.0
    )
    assert r.status_code in (401, 403, 422), r.status_code
