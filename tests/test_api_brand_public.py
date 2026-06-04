"""M7 step 4: GET /api/brand — unauthenticated, returns the resolved brand.

The SPA bootstrap and the server-rendered login page both consume this
endpoint. It must NOT require a session cookie — even an unauthenticated
visitor on the login page sees the org logo.
"""

from __future__ import annotations

import importlib

import pytest
from fastapi.testclient import TestClient


EXPECTED_KEYS = {
    "org_name",
    "logo_url",
    "favicon_url",
    "primary_hex",
    "accent_hex",
    "domain",
    "login_tagline",
    "assets_dir",
}


def _set_org_env(monkeypatch):
    monkeypatch.setenv("ORG_NAME", "Acme Corp")
    monkeypatch.setenv("ORG_LOGO_URL", "/brand/acme-logo.svg")
    monkeypatch.setenv("ORG_FAVICON_URL", "/brand/favicon.ico")
    monkeypatch.setenv("ORG_PRIMARY", "#1e40af")
    monkeypatch.setenv("ORG_ACCENT", "#f97316")
    monkeypatch.setenv("ORG_DOMAIN", "claude.acme.com")
    monkeypatch.setenv(
        "ORG_LOGIN_TAGLINE", "Engineering observability for our Anthropic deployment."
    )


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://mock-oidc:8080")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "cfo-web")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "cfo-web-secret")
    monkeypatch.setenv("CFO_SESSION_SECRET", "test-session-secret")
    _set_org_env(monkeypatch)

    import cfo_web.app as app_mod
    import cfo_web.brand_store as bs_mod

    bs_mod.set_brand_store(bs_mod.InMemoryBrandStore())
    importlib.reload(app_mod)
    return TestClient(app_mod.app), bs_mod


def test_get_api_brand_is_unauthenticated(client):
    tc, _ = client
    # No session cookie; no X-Auth-Role header. Must succeed.
    resp = tc.get("/api/brand")
    assert resp.status_code == 200, resp.text


def test_get_api_brand_returns_resolved_env_values(client):
    tc, _ = client
    body = tc.get("/api/brand").json()
    assert body["org_name"] == "Acme Corp"
    assert body["logo_url"] == "/brand/acme-logo.svg"
    assert body["favicon_url"] == "/brand/favicon.ico"
    assert body["primary_hex"] == "#1e40af"
    assert body["accent_hex"] == "#f97316"
    assert body["domain"] == "claude.acme.com"
    assert (
        body["login_tagline"]
        == "Engineering observability for our Anthropic deployment."
    )
    assert body["assets_dir"] == "/app/brand"


def test_get_api_brand_response_has_exact_key_set(client):
    tc, _ = client
    body = tc.get("/api/brand").json()
    assert set(body.keys()) == EXPECTED_KEYS, (
        f"unexpected keys: {set(body.keys()) ^ EXPECTED_KEYS}"
    )


def test_get_api_brand_db_row_fills_env_unset_field(client, monkeypatch):
    tc, bs_mod = client
    # Unset ORG_NAME so the DB row gets a chance.
    monkeypatch.delenv("ORG_NAME", raising=False)
    from cfo_web.brand import BrandRow

    bs_mod.get_brand_store().upsert(BrandRow(org_name="From DB"))
    body = tc.get("/api/brand").json()
    assert body["org_name"] == "From DB"


def test_get_api_brand_env_wins_over_db_row(client):
    tc, bs_mod = client
    from cfo_web.brand import BrandRow

    bs_mod.get_brand_store().upsert(BrandRow(org_name="Shadowed"))
    body = tc.get("/api/brand").json()
    # ORG_NAME env stays "Acme Corp" — DB row is invisible.
    assert body["org_name"] == "Acme Corp"


def test_get_api_brand_no_extra_keys_even_after_db_upsert(client):
    tc, bs_mod = client
    from cfo_web.brand import BrandRow

    bs_mod.get_brand_store().upsert(
        BrandRow(org_name="X", custom_css=".body { font-size: 14px; }")
    )
    body = tc.get("/api/brand").json()
    # custom_css is NOT surfaced on /api/brand in v1.
    assert "custom_css" not in body
    assert set(body.keys()) == EXPECTED_KEYS
