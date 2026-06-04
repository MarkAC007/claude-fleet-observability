"""M7 steps 5 & 6: /api/admin/brand — GET (display) + PUT (override).

GET returns the resolved brand PLUS per-field `env_locked` map + `assets_dir`
+ filesystem-paths metadata so the admin UI can render env-pinned fields
read-only and point ops at the right disk location for logo/favicon drops.

PUT upserts the brand row (`extra='forbid'` rejects unknown keys), writes an
audit_log row (`action='brand.update'`), and is rejected for non-admin roles.
There is NO upload endpoint — DESIGN §15 #10.
"""

from __future__ import annotations

import importlib

import pytest
from fastapi.testclient import TestClient


def _set_org_env(monkeypatch):
    # Only ORG_NAME pinned at deploy. Others fall to DB / default.
    monkeypatch.setenv("ORG_NAME", "Env Org")
    for k in (
        "ORG_LOGO_URL",
        "ORG_FAVICON_URL",
        "ORG_PRIMARY",
        "ORG_ACCENT",
        "ORG_DOMAIN",
        "ORG_LOGIN_TAGLINE",
    ):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://mock-oidc:8080")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "cfo-web")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "cfo-web-secret")
    monkeypatch.setenv("CFO_SESSION_SECRET", "test-session-secret")
    _set_org_env(monkeypatch)

    import cfo_web.app as app_mod
    import cfo_web.audit_log as al_mod
    import cfo_web.brand_store as bs_mod

    bs_mod.set_brand_store(bs_mod.InMemoryBrandStore())
    al_mod.set_audit_log_store(al_mod.InMemoryAuditLogStore())
    importlib.reload(app_mod)
    return TestClient(app_mod.app), bs_mod, al_mod


# ---------- GET /api/admin/brand --------------------------------------------


def test_admin_get_returns_resolved_brand_plus_metadata(client):
    tc, _, _ = client
    resp = tc.get("/api/admin/brand", headers={"X-Auth-Role": "admin"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["brand"]["org_name"] == "Env Org"
    # env_locked map: ORG_NAME set, others not.
    assert body["env_locked"]["org_name"] is True
    assert body["env_locked"]["logo_url"] is False
    assert body["assets_dir"] == "/app/brand"
    # Filesystem paths for ops:
    paths = body["paths"]
    assert paths["logo"].startswith("/app/brand/")
    assert paths["favicon"].startswith("/app/brand/")


def test_admin_get_exposes_env_locked_for_every_field(client):
    tc, _, _ = client
    body = tc.get("/api/admin/brand", headers={"X-Auth-Role": "admin"}).json()
    locked = body["env_locked"]
    assert set(locked.keys()) == {
        "org_name",
        "logo_url",
        "favicon_url",
        "primary_hex",
        "accent_hex",
        "domain",
        "login_tagline",
    }


def test_admin_get_member_403(client):
    tc, _, _ = client
    resp = tc.get("/api/admin/brand", headers={"X-Auth-Role": "member"})
    assert resp.status_code == 403


def test_admin_get_viewer_403(client):
    tc, _, _ = client
    resp = tc.get("/api/admin/brand", headers={"X-Auth-Role": "viewer"})
    assert resp.status_code == 403


def test_admin_get_anon_403(client):
    tc, _, _ = client
    resp = tc.get("/api/admin/brand")  # no role header
    assert resp.status_code == 403


# ---------- PUT /api/admin/brand --------------------------------------------


def test_admin_put_upserts_row_and_writes_audit_log(client):
    tc, bs_mod, al_mod = client
    body = {
        "org_name": "Override",
        "logo_url": "/brand/over.svg",
        "favicon_url": "/brand/over.ico",
        "primary_hex": "#001100",
        "accent_hex": "#220022",
        "custom_css": ".banner { display: none; }",
    }
    resp = tc.put(
        "/api/admin/brand",
        headers={"X-Auth-Role": "admin", "X-Auth-User-Id": "42"},
        json=body,
    )
    assert resp.status_code == 200, resp.text
    row = bs_mod.get_brand_store().get()
    assert row is not None
    assert row.org_name == "Override"
    assert row.logo_url == "/brand/over.svg"
    assert row.custom_css == ".banner { display: none; }"

    rows = al_mod.get_audit_log_store().list_all()
    assert len(rows) == 1
    audit = rows[0]
    assert audit.action == "brand.update"
    assert audit.actor_user_id == 42
    assert audit.after_json["org_name"] == "Override"
    # before_json captures the previous DB-row state — None on first write.
    assert audit.before_json is None or audit.before_json == {}


def test_admin_put_second_write_captures_before_state(client):
    tc, bs_mod, al_mod = client
    tc.put(
        "/api/admin/brand",
        headers={"X-Auth-Role": "admin"},
        json={"org_name": "First"},
    )
    tc.put(
        "/api/admin/brand",
        headers={"X-Auth-Role": "admin"},
        json={"org_name": "Second"},
    )
    rows = al_mod.get_audit_log_store().list_all()
    assert len(rows) == 2
    # The second audit row's before_json reflects the first write.
    assert rows[1].before_json["org_name"] == "First"
    assert rows[1].after_json["org_name"] == "Second"


def test_admin_put_member_403_and_row_unchanged(client):
    tc, bs_mod, al_mod = client
    resp = tc.put(
        "/api/admin/brand",
        headers={"X-Auth-Role": "member"},
        json={"org_name": "Sneaky"},
    )
    assert resp.status_code == 403
    assert bs_mod.get_brand_store().get() is None
    assert al_mod.get_audit_log_store().list_all() == []


def test_admin_put_viewer_403(client):
    tc, _, _ = client
    resp = tc.put(
        "/api/admin/brand",
        headers={"X-Auth-Role": "viewer"},
        json={"org_name": "Sneaky"},
    )
    assert resp.status_code == 403


def test_admin_put_unknown_key_rejected_422(client):
    tc, bs_mod, _ = client
    resp = tc.put(
        "/api/admin/brand",
        headers={"X-Auth-Role": "admin"},
        json={"org_name": "X", "tenant_id": "evil"},
    )
    assert resp.status_code == 422
    assert bs_mod.get_brand_store().get() is None


def test_admin_put_does_not_accept_assets_dir_override(client):
    tc, bs_mod, _ = client
    # assets_dir is a fixed compose-mount path; operators don't get to change it.
    resp = tc.put(
        "/api/admin/brand",
        headers={"X-Auth-Role": "admin"},
        json={"org_name": "X", "assets_dir": "/somewhere/evil"},
    )
    assert resp.status_code == 422


def test_admin_put_then_get_brand_returns_db_for_env_unset_fields(client):
    tc, _, _ = client
    tc.put(
        "/api/admin/brand",
        headers={"X-Auth-Role": "admin"},
        json={"org_name": "X", "logo_url": "/brand/x.svg"},
    )
    # ORG_LOGO_URL is env-unset, so DB wins; ORG_NAME is env-pinned, env wins.
    body = tc.get("/api/brand").json()
    assert body["org_name"] == "Env Org"  # env wins
    assert body["logo_url"] == "/brand/x.svg"  # DB fills env-unset field


def test_no_post_upload_endpoint_exists(client):
    """DESIGN §15 #10: no upload-via-admin-UI in v1."""
    tc, _, _ = client
    resp = tc.post(
        "/api/admin/brand/upload",
        headers={"X-Auth-Role": "admin"},
        files={"file": ("logo.svg", b"<svg/>", "image/svg+xml")},
    )
    # Endpoint must not exist — 404, 405, or 422; any of which proves no
    # upload handler is registered.
    assert resp.status_code in (404, 405, 422)
