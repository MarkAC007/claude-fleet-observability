"""GH #85 / CFO-03 — browser-hardening response headers + cookie Secure."""

from __future__ import annotations

from importlib import reload

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("CFO_SESSION_SECRET", "x" * 64)
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://issuer.test")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "test")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "test")
    monkeypatch.setenv("CFO_OIDC_REDIRECT_URI", "http://test/cb")
    monkeypatch.delenv("CFO_DB_DSN", raising=False)
    monkeypatch.delenv("CFO_AGENT_TOKEN", raising=False)
    monkeypatch.delenv("CFO_ALLOW_DEFAULT_SECRETS", raising=False)
    import cfo_web.app as appmod

    reload(appmod)
    return TestClient(appmod.app)


def test_csp_set_on_login_page(client):
    r = client.get("/auth/login")
    assert r.status_code == 200
    assert "default-src 'self'" in r.headers.get("content-security-policy", "")
    assert "frame-ancestors 'none'" in r.headers.get("content-security-policy", "")


def test_x_frame_options_deny_on_login_page(client):
    r = client.get("/auth/login")
    assert r.headers.get("x-frame-options") == "DENY"


def test_x_content_type_options_nosniff(client):
    r = client.get("/auth/login")
    assert r.headers.get("x-content-type-options") == "nosniff"


def test_hsts_set_on_all_responses(client):
    r = client.get("/auth/login")
    assert "max-age=" in r.headers.get("strict-transport-security", "")


def test_referrer_policy_set(client):
    r = client.get("/auth/login")
    assert r.headers.get("referrer-policy") == "no-referrer"


def test_headers_on_api_404_response(client):
    """Security headers must be present on every response, including
    404s. `/api/...` paths aren't covered by the SPA catchall, so they
    legitimately 404 — a good probe surface."""
    r = client.get("/api/this-endpoint-does-not-exist")
    assert r.status_code == 404
    assert r.headers.get("x-frame-options") == "DENY"
    assert r.headers.get("x-content-type-options") == "nosniff"


def test_secure_cookie_in_production_mode(monkeypatch):
    """When neither CFO_COOKIE_SECURE nor CFO_ALLOW_DEFAULT_SECRETS is set,
    the cookie Secure flag defaults ON. Production deployments must NOT
    leak the session cookie over plaintext HTTP."""
    monkeypatch.setenv("CFO_SESSION_SECRET", "z" * 64)
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://issuer.test")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "test")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "test")
    monkeypatch.setenv("CFO_OIDC_REDIRECT_URI", "http://test/cb")
    monkeypatch.delenv("CFO_DB_DSN", raising=False)
    monkeypatch.delenv("CFO_ALLOW_DEFAULT_SECRETS", raising=False)
    monkeypatch.delenv("CFO_COOKIE_SECURE", raising=False)
    import cfo_web.app as appmod

    reload(appmod)
    assert appmod._cookie_secure() is True


def test_secure_cookie_explicit_off(monkeypatch):
    """CFO_COOKIE_SECURE=0 lets dev TestClient cookies survive plain HTTP."""
    monkeypatch.setenv("CFO_SESSION_SECRET", "z" * 64)
    monkeypatch.setenv("CFO_COOKIE_SECURE", "0")
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://issuer.test")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "test")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "test")
    monkeypatch.setenv("CFO_OIDC_REDIRECT_URI", "http://test/cb")
    monkeypatch.delenv("CFO_DB_DSN", raising=False)
    import cfo_web.app as appmod

    reload(appmod)
    assert appmod._cookie_secure() is False


def test_dev_alias_off(monkeypatch):
    """CFO_ALLOW_DEFAULT_SECRETS=1 implies dev mode → Secure cookies off
    by default (operator hasn't explicitly opted in via CFO_COOKIE_SECURE)."""
    monkeypatch.setenv("CFO_SESSION_SECRET", "dev-secret-change-me")
    monkeypatch.setenv("CFO_ALLOW_DEFAULT_SECRETS", "1")
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://issuer.test")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "test")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "test")
    monkeypatch.setenv("CFO_OIDC_REDIRECT_URI", "http://test/cb")
    monkeypatch.delenv("CFO_DB_DSN", raising=False)
    monkeypatch.delenv("CFO_COOKIE_SECURE", raising=False)
    import cfo_web.app as appmod

    reload(appmod)
    assert appmod._cookie_secure() is False
