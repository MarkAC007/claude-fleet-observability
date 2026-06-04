"""Step 6 — POST /api/admin/bootstrap/init.

Server-side mint surface that replaces the broken CFO_BOOTSTRAP_CODE env-var
flow. Gated identically to POST /api/admin/bootstrap; one-shot per process
and refuses after a successful consume of the existing mint.
"""

from __future__ import annotations

import importlib
import re

import pytest
from fastapi.testclient import TestClient


CODE_RE = re.compile(r"^[A-Z2-7]{16}$")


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
    return TestClient(app_mod.app), al_mod, bcs_mod


def test_init_refused_when_first_run_unset(client, monkeypatch) -> None:
    c, _al, _bcs = client
    monkeypatch.delenv("CFO_FIRST_RUN", raising=False)
    r = c.post("/api/admin/bootstrap/init")
    assert r.status_code == 403
    assert "first-run" in r.json()["detail"].lower()


def test_init_mints_16_char_base32_and_audits(client, monkeypatch) -> None:
    c, al, _bcs = client
    monkeypatch.setenv("CFO_FIRST_RUN", "1")

    r = c.post("/api/admin/bootstrap/init")
    assert r.status_code == 200, r.text
    body = r.json()
    code = body.get("one_time_code")
    assert isinstance(code, str) and CODE_RE.match(code), (
        f"expected 16-char base32, got {code!r}"
    )

    # Audit row, but NEVER with the code inside.
    rows = al.get_audit_log_store().list_all()
    init_rows = [row for row in rows if row.action == "bootstrap_init"]
    assert len(init_rows) == 1, init_rows
    flat = repr(init_rows[0])
    assert code not in flat, "one-time code leaked into bootstrap_init audit row"


def test_init_refuses_second_mint(client, monkeypatch) -> None:
    c, _al, _bcs = client
    monkeypatch.setenv("CFO_FIRST_RUN", "1")

    r1 = c.post("/api/admin/bootstrap/init")
    assert r1.status_code == 200, r1.text
    r2 = c.post("/api/admin/bootstrap/init")
    assert r2.status_code == 403
    assert "minted" in r2.json()["detail"].lower()


def test_init_refused_after_successful_bootstrap(client, monkeypatch) -> None:
    c, _al, _bcs = client
    monkeypatch.setenv("CFO_FIRST_RUN", "1")

    init = c.post("/api/admin/bootstrap/init")
    assert init.status_code == 200, init.text
    code = init.json()["one_time_code"]

    boot = c.post(
        "/api/admin/bootstrap",
        json={"email": "admin@example.com", "one_time_code": code},
    )
    assert boot.status_code == 200, boot.text

    # After consume, a fresh init MUST refuse — even with first-run still set.
    again = c.post("/api/admin/bootstrap/init")
    assert again.status_code == 403
    assert "consumed" in again.json()["detail"].lower()
