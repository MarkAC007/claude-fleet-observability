"""POST /api/admin/bootstrap — first-run admin mint surface.

The gate is `CFO_FIRST_RUN=1` in env AND a not-yet-consumed mint held by
`BootstrapCodeStore` (PR #21 finding #2 — the prior `CFO_BOOTSTRAP_CODE`
env-var flow was broken because compose.yaml never passed the code through
to the web container).

Once consumed, the in-process store latch flips and audit_log records the
`bootstrap_admin` row so a second call refuses across process restarts.
"""

from __future__ import annotations

import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://mock-oidc:8080")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "cfo-web")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "cfo-web-secret")
    monkeypatch.setenv("CFO_SESSION_SECRET", "test-session-secret")
    monkeypatch.setenv("ORG_NAME", "Test Org")
    monkeypatch.delenv("CFO_FIRST_RUN", raising=False)

    import cfo_web.audit_log as al_mod
    import cfo_web.users as users_mod
    import cfo_web.bootstrap_code_store as bcs_mod
    al_mod.set_audit_log_store(al_mod.InMemoryAuditLogStore())
    users_mod.set_user_store(users_mod.InMemoryUserStore())
    bcs_mod.set_bootstrap_code_store(bcs_mod.InMemoryBootstrapCodeStore())

    import cfo_web.app as app_mod
    importlib.reload(app_mod)
    return TestClient(app_mod.app), al_mod, users_mod, bcs_mod


def test_bootstrap_refused_when_first_run_unset(client, monkeypatch) -> None:
    c, _al, _users, _bcs = client
    monkeypatch.delenv("CFO_FIRST_RUN", raising=False)
    r = c.post(
        "/api/admin/bootstrap",
        json={"email": "admin@example.com", "one_time_code": "AAAAAAAAAAAAAAAA"},
    )
    assert r.status_code == 403
    assert "first-run" in r.json()["detail"].lower()


def test_bootstrap_accepts_first_call_with_correct_code(client, monkeypatch) -> None:
    c, al, _users, bcs = client
    monkeypatch.setenv("CFO_FIRST_RUN", "1")
    code = bcs.get_bootstrap_code_store().mint()

    r = c.post(
        "/api/admin/bootstrap",
        json={"email": "admin@example.com", "one_time_code": code},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["email"] == "admin@example.com"
    assert body["role"] == "admin"

    rows = al.get_audit_log_store().list_all()
    bootstrap_rows = [row for row in rows if row.action == "bootstrap_admin"]
    assert len(bootstrap_rows) == 1
    after = bootstrap_rows[0].after_json or {}
    assert "admin@example.com" in after.get("email", "")
    # The one-time code MUST NOT appear anywhere on the audit row (the row
    # exists forever; the code does not).
    flat = repr(bootstrap_rows[0])
    assert code not in flat, "one-time code leaked into audit log"


def test_bootstrap_rejects_wrong_code(client, monkeypatch) -> None:
    c, _al, _users, bcs = client
    monkeypatch.setenv("CFO_FIRST_RUN", "1")
    bcs.get_bootstrap_code_store().mint()  # outstanding mint, not the one we'll send
    r = c.post(
        "/api/admin/bootstrap",
        json={"email": "admin@example.com", "one_time_code": "WRONGWRONGWRONGW"},
    )
    assert r.status_code == 403
    assert "code" in r.json()["detail"].lower()


def test_bootstrap_refuses_second_call_after_consumed(
    client, monkeypatch
) -> None:
    c, _al, _users, bcs = client
    monkeypatch.setenv("CFO_FIRST_RUN", "1")
    code = bcs.get_bootstrap_code_store().mint()

    r1 = c.post(
        "/api/admin/bootstrap",
        json={"email": "admin@example.com", "one_time_code": code},
    )
    assert r1.status_code == 200

    # Even with first-run still set, a second consume must refuse — the
    # in-process store latch AND the audit row both block it.
    r2 = c.post(
        "/api/admin/bootstrap",
        json={"email": "second@example.com", "one_time_code": code},
    )
    assert r2.status_code == 403
    assert "already" in r2.json()["detail"].lower()
