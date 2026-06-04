"""Local-account fallback for bootstrap admin (DESIGN §5):

- On startup, if CFO_BOOTSTRAP_ADMIN_EMAIL / _PASSWORD are set and the
  local_accounts table is empty, seed a bcrypt-hashed admin row + linked
  users row (role=admin, account_uuid/enduser_id NULL).
- POST /auth/local accepts email + password (form), validates against the
  stored bcrypt hash, issues a session cookie on success.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client_admin_seeded(monkeypatch):
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://mock-oidc:8080")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "cfo-web")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "cfo-web-secret")
    monkeypatch.setenv("CFO_SESSION_SECRET", "test-session-secret")
    # GH #85: CFO_COOKIE_SECURE=0 so cookies set by /auth/local survive the
    # TestClient's plain-HTTP transport. Production deployments must NOT
    # set this; the env-driven default (Secure=True when not in dev) is
    # what blocks plaintext-HTTP cookie leakage in the wild.
    monkeypatch.setenv("CFO_COOKIE_SECURE", "0")
    monkeypatch.setenv("CFO_BOOTSTRAP_ADMIN_EMAIL", "admin@example.com")
    monkeypatch.setenv("CFO_BOOTSTRAP_ADMIN_PASSWORD", "s3cret-1234")
    import importlib

    import cfo_web.app as app_mod
    import cfo_web.local_auth as local_mod
    import cfo_web.users as users_mod

    store = users_mod.InMemoryUserStore()
    users_mod.set_user_store(store)
    local_store = local_mod.InMemoryLocalStore()
    local_mod.set_local_store(local_store)
    importlib.reload(app_mod)

    # Re-attach the in-memory stores after the reload (reload re-imports modules).
    users_mod.set_user_store(store)
    local_mod.set_local_store(local_store)

    # Trigger bootstrap seed.
    local_mod.seed_bootstrap_admin(store, local_store)

    return TestClient(app_mod.app), store, local_store


def test_bootstrap_admin_seeded(client_admin_seeded):
    _, users, locals_ = client_admin_seeded
    assert len(list(users._rows.values())) == 1
    row = list(users._rows.values())[0]
    assert row.role == "admin"
    assert row.account_uuid is None
    assert row.enduser_id is None
    assert row.email == "admin@example.com"
    assert row.email_normalized == "admin@example.com"

    la = locals_.find_by_email_normalized("admin@example.com")
    assert la is not None
    assert la.user_id == row.id
    assert la.password_hash != "s3cret-1234"  # bcrypt-hashed, not plaintext


def test_local_login_with_valid_creds_sets_session(client_admin_seeded):
    tc, _, _ = client_admin_seeded
    r = tc.post(
        "/auth/local",
        data={"email": "admin@example.com", "password": "s3cret-1234"},
        follow_redirects=False,
    )
    assert r.status_code in (200, 302), r.text
    sc = r.headers.get("set-cookie", "")
    assert "cfo_session=" in sc
    assert "HttpOnly".lower() in sc.lower()


def test_local_login_success_writes_audit_row(client_admin_seeded):
    """Regression for #31: every successful local-form login must write a
    `login.local_form` row to audit_log so compliance reviewers can see who
    used the password fallback and when. Failed attempts do NOT audit (the
    surface is intentionally constant-time-ish; a leaked log of failed
    attempts is also a username-enumeration surface)."""
    from cfo_web.audit_log import get_audit_log_store

    tc, users, _ = client_admin_seeded
    before = get_audit_log_store().count(action="login.local_form")

    r = tc.post(
        "/auth/local",
        data={"email": "admin@example.com", "password": "s3cret-1234"},
        follow_redirects=False,
    )
    assert r.status_code in (200, 302), r.text

    after = get_audit_log_store().count(action="login.local_form")
    assert after == before + 1, (
        "successful local-form login must append exactly one login.local_form audit row"
    )

    # Verify the actor on the new row.
    rows = get_audit_log_store().query(action="login.local_form", limit=10)
    assert rows, "audit_log must contain at least one login.local_form row"
    latest = rows[-1] if rows[-1].actor_user_id else rows[0]
    user_id = list(users._rows.keys())[0]
    assert latest.actor_user_id == user_id


def test_local_login_failure_does_not_audit(client_admin_seeded):
    """Failed attempts must NOT write to audit_log (username-enumeration
    surface). Compliance + ops can infer attack patterns from request logs."""
    from cfo_web.audit_log import get_audit_log_store

    tc, _, _ = client_admin_seeded
    before = get_audit_log_store().count(action="login.local_form")

    tc.post(
        "/auth/local",
        data={"email": "admin@example.com", "password": "WRONG"},
        follow_redirects=False,
    )
    tc.post(
        "/auth/local",
        data={"email": "nobody@example.com", "password": "anything"},
        follow_redirects=False,
    )

    after = get_audit_log_store().count(action="login.local_form")
    assert after == before, "failed local-form attempts must NOT touch audit_log"


def test_local_login_with_bad_password_returns_401(client_admin_seeded):
    tc, _, _ = client_admin_seeded
    r = tc.post(
        "/auth/local",
        data={"email": "admin@example.com", "password": "WRONG"},
        follow_redirects=False,
    )
    assert r.status_code == 401


def test_local_login_with_unknown_email_returns_401(client_admin_seeded):
    tc, _, _ = client_admin_seeded
    r = tc.post(
        "/auth/local",
        data={"email": "ghost@example.com", "password": "anything"},
        follow_redirects=False,
    )
    assert r.status_code == 401


def test_seed_is_idempotent(client_admin_seeded):
    _, users, locals_ = client_admin_seeded
    import cfo_web.local_auth as local_mod

    local_mod.seed_bootstrap_admin(users, locals_)
    # Still one user, one local_account.
    assert len(list(users._rows.values())) == 1
    assert locals_.count() == 1


def test_session_from_local_login_yields_admin_forward(client_admin_seeded):
    tc, _, _ = client_admin_seeded
    r = tc.post(
        "/auth/local",
        data={"email": "admin@example.com", "password": "s3cret-1234"},
        follow_redirects=False,
    )
    assert r.status_code in (200, 302)
    # Reuse the cookie jar on the client to GET /auth/forward.
    r2 = tc.get("/auth/forward")
    assert r2.status_code == 200
    assert r2.headers["x-auth-role"] == "admin"
    assert r2.headers.get("x-auth-account-uuid", "") == ""
    assert r2.headers.get("x-auth-enduser-id", "") == ""


# --- bcrypt 72-byte truncation guard (codex finding on PR #66/#67) ---


def test_hash_password_handles_passwords_longer_than_72_bytes():
    """bcrypt 5+ raises ValueError for inputs > 72 bytes; bcrypt 4.x
    silently truncated. hash_password truncates explicitly so the
    bootstrap seed path never crashes regardless of installed bcrypt
    major. Verify with a 200-byte password."""
    from cfo_web.local_auth import hash_password, verify_password

    long_password = "a" * 200
    hashed = hash_password(long_password)
    assert hashed, "hash_password must produce a hash for > 72-byte input"
    # And the matching verify path must agree.
    assert verify_password(long_password, hashed) is True
    # A 72-byte prefix produces the same hash decision (truncation
    # is the bcrypt invariant we're surfacing).
    assert verify_password("a" * 72, hashed) is True
    # A genuinely different password must NOT match.
    assert verify_password("b" * 200, hashed) is False
