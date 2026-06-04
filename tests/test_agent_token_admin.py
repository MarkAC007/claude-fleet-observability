"""M6 step 6 — GET /api/agent/tokens + DELETE /api/agent/tokens/{id}.

- Admin: GET sees every row (with `?mine=1` narrows to admin's own).
- Member: GET only sees own rows (regardless of `?mine=1`).
- DELETE: admin can revoke any; member can revoke own only.
- Revoke is idempotent (already-revoked → 200 no-op, no audit duplicate).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _reset_stores():
    from cfo_web import agent_tokens

    agent_tokens.set_agent_token_store(agent_tokens.InMemoryAgentTokenStore())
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


def _admin_headers(uid: int = 1):
    return {"X-Auth-Role": "admin", "X-Auth-User-Id": str(uid)}


def _member_headers(uid: int):
    return {"X-Auth-Role": "member", "X-Auth-User-Id": str(uid)}


def _issue_token(client, uid: int, *, machine_id: str = "m") -> dict:
    code_resp = client.post("/api/agent/connect-code", headers=_member_headers(uid))
    code = code_resp.json()["code"]
    claim_resp = client.post(
        "/api/agent/claim",
        json={
            "code": code,
            "machine_id": machine_id,
            "machine_name": machine_id.upper(),
        },
    )
    return claim_resp.json()


def test_admin_sees_all_tokens(client):
    _issue_token(client, uid=7, machine_id="alice")
    _issue_token(client, uid=8, machine_id="bob")
    resp = client.get("/api/agent/tokens", headers=_admin_headers(uid=1))
    assert resp.status_code == 200
    rows = resp.json()["tokens"]
    user_ids = sorted(r["user_id"] for r in rows)
    assert user_ids == [7, 8]
    # Anti: no plaintext token returned in the list.
    for r in rows:
        assert "token" not in r
        assert "token_hash" not in r


def test_member_sees_only_own_tokens(client):
    _issue_token(client, uid=7, machine_id="alice")
    _issue_token(client, uid=8, machine_id="bob")
    resp = client.get("/api/agent/tokens", headers=_member_headers(uid=7))
    assert resp.status_code == 200
    rows = resp.json()["tokens"]
    assert len(rows) == 1
    assert rows[0]["user_id"] == 7


def test_admin_with_mine_narrows_to_self(client):
    _issue_token(client, uid=1, machine_id="adminbox")
    _issue_token(client, uid=8, machine_id="bob")
    resp = client.get("/api/agent/tokens?mine=1", headers=_admin_headers(uid=1))
    assert resp.status_code == 200
    rows = resp.json()["tokens"]
    assert len(rows) == 1
    assert rows[0]["user_id"] == 1


def test_delete_admin_revokes_any(client):
    _issue_token(client, uid=7, machine_id="alice")
    # Find the token id.
    resp = client.get("/api/agent/tokens", headers=_admin_headers(uid=1))
    tid = resp.json()["tokens"][0]["id"]
    rev = client.delete(f"/api/agent/tokens/{tid}", headers=_admin_headers(uid=1))
    assert rev.status_code == 200
    resp2 = client.get("/api/agent/tokens", headers=_admin_headers(uid=1))
    revoked = resp2.json()["tokens"][0]
    assert revoked["revoked_at"] is not None


def test_delete_member_can_revoke_own(client):
    _issue_token(client, uid=7, machine_id="alice")
    resp = client.get("/api/agent/tokens", headers=_member_headers(uid=7))
    tid = resp.json()["tokens"][0]["id"]
    rev = client.delete(f"/api/agent/tokens/{tid}", headers=_member_headers(uid=7))
    assert rev.status_code == 200


def test_delete_member_cannot_revoke_others(client):
    _issue_token(client, uid=7, machine_id="alice")
    resp = client.get("/api/agent/tokens", headers=_admin_headers(uid=1))
    tid = resp.json()["tokens"][0]["id"]
    rev = client.delete(f"/api/agent/tokens/{tid}", headers=_member_headers(uid=8))
    assert rev.status_code == 403


def test_delete_writes_audit_once(client):
    from cfo_web.audit_log import get_audit_log_store

    _issue_token(client, uid=7, machine_id="alice")
    resp = client.get("/api/agent/tokens", headers=_admin_headers(uid=1))
    tid = resp.json()["tokens"][0]["id"]
    before = len(
        [
            r
            for r in get_audit_log_store().list_all()
            if r.action == "agent_token_revoke"
        ]
    )
    client.delete(f"/api/agent/tokens/{tid}", headers=_admin_headers(uid=1))
    once = len(
        [
            r
            for r in get_audit_log_store().list_all()
            if r.action == "agent_token_revoke"
        ]
    )
    # Idempotent: second revoke MUST NOT add a second audit row.
    client.delete(f"/api/agent/tokens/{tid}", headers=_admin_headers(uid=1))
    twice = len(
        [
            r
            for r in get_audit_log_store().list_all()
            if r.action == "agent_token_revoke"
        ]
    )
    assert once == before + 1
    assert twice == once


def test_get_requires_session(client):
    resp = client.get("/api/agent/tokens")
    assert resp.status_code == 401
