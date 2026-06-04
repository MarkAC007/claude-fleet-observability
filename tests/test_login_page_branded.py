"""M7 step 9: GET /auth/login renders a server-side branded login page;
OIDC kickoff moves to /auth/login/oidc.

Page is server-rendered HTML (zero JS dependency) so it works without the
SPA bundle and for unauthenticated visitors. It surfaces the resolved
brand (org name, tagline, logo, favicon), an SSO button (link to OIDC
kickoff), and a local-account form for the bootstrap admin.

Anti: no JS dependency.
Anti: brand values from env are visible verbatim in the rendered HTML.
"""

from __future__ import annotations

import importlib

import pytest
import respx
import httpx
from fastapi.testclient import TestClient


def _set_env(monkeypatch):
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://mock-oidc:8080")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "cfo-web")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "cfo-web-secret")
    monkeypatch.setenv("CFO_SESSION_SECRET", "test-session-secret")
    monkeypatch.setenv("ORG_NAME", "Globex Co")
    monkeypatch.setenv("ORG_LOGO_URL", "/brand/globex-logo.svg")
    monkeypatch.setenv("ORG_FAVICON_URL", "/brand/globex.ico")
    monkeypatch.setenv("ORG_PRIMARY", "#10b981")
    monkeypatch.setenv("ORG_ACCENT", "#fb923c")
    monkeypatch.setenv("ORG_DOMAIN", "claude.globex.com")
    monkeypatch.setenv("ORG_LOGIN_TAGLINE", "Engineering observability at Globex.")


@pytest.fixture()
def client(monkeypatch):
    _set_env(monkeypatch)
    import cfo_web.app as app_mod
    import cfo_web.brand_store as bs_mod

    bs_mod.set_brand_store(bs_mod.InMemoryBrandStore())
    importlib.reload(app_mod)
    return TestClient(app_mod.app)


def test_login_page_returns_html_200(client):
    resp = client.get("/auth/login")
    assert resp.status_code == 200, resp.text
    assert "text/html" in resp.headers.get("content-type", "")


def test_login_page_contains_org_name(client):
    body = client.get("/auth/login").text
    assert "Globex Co" in body


def test_login_page_contains_login_tagline(client):
    body = client.get("/auth/login").text
    assert "Engineering observability at Globex." in body


def test_login_page_contains_logo_img(client):
    body = client.get("/auth/login").text
    assert "/brand/globex-logo.svg" in body
    assert "<img" in body


def test_login_page_contains_favicon_link(client):
    body = client.get("/auth/login").text
    assert 'rel="icon"' in body
    assert "/brand/globex.ico" in body


def test_login_page_links_to_oidc_kickoff(client):
    body = client.get("/auth/login").text
    assert "/auth/login/oidc" in body


def test_login_page_includes_local_account_form(client):
    body = client.get("/auth/login").text
    # Form must POST to /auth/local with email + password fields.
    assert 'method="post"' in body.lower() or "method='post'" in body.lower()
    assert "/auth/local" in body
    assert 'name="email"' in body
    assert 'name="password"' in body


def test_login_page_has_no_inline_or_external_scripts(client):
    """Login page must work with JS disabled (Anti)."""
    body = client.get("/auth/login").text.lower()
    assert "<script" not in body, "login page must be zero-JS"


def test_login_page_escapes_html_in_brand_values(monkeypatch):
    """XSS: if an operator pins ORG_LOGIN_TAGLINE to HTML, it must render
    as text, not as live markup."""
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://mock-oidc:8080")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "cfo-web")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "cfo-web-secret")
    monkeypatch.setenv("CFO_SESSION_SECRET", "test-session-secret")
    monkeypatch.setenv("ORG_NAME", "Globex Co")
    monkeypatch.setenv("ORG_LOGIN_TAGLINE", "<script>alert(1)</script>")
    monkeypatch.setenv("ORG_LOGO_URL", "/brand/x.svg")
    monkeypatch.setenv("ORG_FAVICON_URL", "/brand/x.ico")
    monkeypatch.setenv("ORG_PRIMARY", "#000")
    monkeypatch.setenv("ORG_ACCENT", "#111")
    monkeypatch.setenv("ORG_DOMAIN", "globex.com")

    import cfo_web.app as app_mod
    import cfo_web.brand_store as bs_mod

    bs_mod.set_brand_store(bs_mod.InMemoryBrandStore())
    importlib.reload(app_mod)

    body = TestClient(app_mod.app).get("/auth/login").text
    # The literal angle-brackets are escaped, the live <script> isn't injected.
    assert "<script>alert(1)</script>" not in body
    assert "&lt;script&gt;" in body or "&lt;script" in body


@respx.mock
def test_oidc_kickoff_still_works_at_new_path(client):
    # The kickoff path moved from /auth/login (now the page) to
    # /auth/login/oidc; the redirect to the IdP must still work.
    respx.get("http://mock-oidc:8080/.well-known/openid-configuration").mock(
        return_value=httpx.Response(
            200,
            json={
                "issuer": "http://mock-oidc:8080",
                "authorization_endpoint": "http://mock-oidc:8080/authorize",
                "token_endpoint": "http://mock-oidc:8080/token",
                "jwks_uri": "http://mock-oidc:8080/jwks.json",
                "userinfo_endpoint": "http://mock-oidc:8080/userinfo",
            },
        )
    )
    resp = client.get("/auth/login/oidc", follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["location"].startswith("http://mock-oidc:8080/authorize")
