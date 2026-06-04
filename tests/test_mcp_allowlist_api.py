"""M5 step 8 — /api/mcp/allowlist CRUD endpoints.

GET — any authenticated session.
POST / PATCH / DELETE — admin only; every mutation writes audit_log.
"""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _reset_stores(monkeypatch):
    from cfo_web import mcp_allowlist_store, audit_log

    mcp_allowlist_store.set_mcp_allowlist_store(
        mcp_allowlist_store.InMemoryMcpAllowlistStore()
    )
    audit_log.set_audit_log_store(audit_log.InMemoryAuditLogStore())
    yield


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("CFO_SESSION_SECRET", "test-secret")
    monkeypatch.setenv("CFO_OIDC_ISSUER_URL", "http://mock-oidc.example/")
    monkeypatch.setenv("CFO_OIDC_CLIENT_ID", "cfo-test")
    monkeypatch.setenv("CFO_OIDC_CLIENT_SECRET", "x")
    monkeypatch.setenv("CFO_OIDC_REDIRECT_URI", "http://localhost/auth/callback")
    monkeypatch.setenv("CFO_SKILL_BUNDLE_ROOT", "/tmp/cfo-no-such-bundle-dir")
    from cfo_web.app import app

    return TestClient(app)


def _admin():
    return {"X-Auth-Role": "admin", "X-Auth-User-Id": "99"}


def _member():
    return {"X-Auth-Role": "member", "X-Auth-User-Id": "2"}


# ---------- CRUD path ------------------------------------------------------


def test_post_creates_entry_admin_only(client):
    body = {"server_name": "github", "allowed": True, "notes": "approved by SRE"}
    r = client.post("/api/mcp/allowlist", json=body, headers=_admin())
    assert r.status_code == 201, r.text
    e = r.json()
    assert e["server_name"] == "github"
    assert e["allowed"] is True
    assert "id" in e


def test_post_403_for_member(client):
    body = {"server_name": "github", "allowed": True, "notes": ""}
    r = client.post("/api/mcp/allowlist", json=body, headers=_member())
    assert r.status_code == 403


def test_post_extra_forbid_rejects_unknown_field(client):
    body = {"server_name": "github", "allowed": True, "notes": "", "url": "http://evil"}
    r = client.post("/api/mcp/allowlist", json=body, headers=_admin())
    assert r.status_code == 422


def test_post_duplicate_server_name_returns_409(client):
    body = {"server_name": "github", "allowed": True, "notes": ""}
    r = client.post("/api/mcp/allowlist", json=body, headers=_admin())
    assert r.status_code == 201
    r = client.post("/api/mcp/allowlist", json=body, headers=_admin())
    assert r.status_code == 409


def test_get_list_any_authenticated(client):
    body = {"server_name": "github", "allowed": True, "notes": ""}
    client.post("/api/mcp/allowlist", json=body, headers=_admin())
    r = client.get("/api/mcp/allowlist", headers=_member())
    assert r.status_code == 200
    assert {e["server_name"] for e in r.json()["entries"]} == {"github"}


def test_patch_toggles_allowed_with_audit(client):
    from cfo_web.audit_log import get_audit_log_store

    body = {"server_name": "weird", "allowed": True, "notes": ""}
    e = client.post("/api/mcp/allowlist", json=body, headers=_admin()).json()
    r = client.patch(
        f"/api/mcp/allowlist/{e['id']}",
        json={"allowed": False},
        headers=_admin(),
    )
    assert r.status_code == 200, r.text
    assert r.json()["allowed"] is False
    actions = [row.action for row in get_audit_log_store().list_all()]
    assert "mcp_allowlist.set_allowed" in actions


def test_patch_404_when_missing(client):
    r = client.patch(
        "/api/mcp/allowlist/9999", json={"allowed": True}, headers=_admin()
    )
    assert r.status_code == 404


def test_patch_403_for_member(client):
    body = {"server_name": "x", "allowed": True, "notes": ""}
    e = client.post("/api/mcp/allowlist", json=body, headers=_admin()).json()
    r = client.patch(
        f"/api/mcp/allowlist/{e['id']}", json={"allowed": False}, headers=_member()
    )
    assert r.status_code == 403


def test_delete_removes_with_audit(client):
    from cfo_web.audit_log import get_audit_log_store

    body = {"server_name": "x", "allowed": True, "notes": ""}
    e = client.post("/api/mcp/allowlist", json=body, headers=_admin()).json()
    r = client.delete(f"/api/mcp/allowlist/{e['id']}", headers=_admin())
    assert r.status_code == 204
    assert client.get("/api/mcp/allowlist", headers=_admin()).json()["entries"] == []
    actions = [row.action for row in get_audit_log_store().list_all()]
    assert "mcp_allowlist.delete" in actions


def test_delete_404_when_missing(client):
    r = client.delete("/api/mcp/allowlist/9999", headers=_admin())
    assert r.status_code == 404


def test_delete_403_for_member(client):
    body = {"server_name": "x", "allowed": True, "notes": ""}
    e = client.post("/api/mcp/allowlist", json=body, headers=_admin()).json()
    r = client.delete(f"/api/mcp/allowlist/{e['id']}", headers=_member())
    assert r.status_code == 403


def test_post_audit_log_records_actor_and_after(client):
    from cfo_web.audit_log import get_audit_log_store

    body = {"server_name": "y", "allowed": True, "notes": "ok"}
    client.post("/api/mcp/allowlist", json=body, headers=_admin())
    rows = get_audit_log_store().list_all()
    row = next(r for r in rows if r.action == "mcp_allowlist.create")
    assert row.actor_user_id == 99
    assert row.after_json["server_name"] == "y"
