"""M6 step 7 — GET + PUT /api/agent/release.

GET is bearer-authed:
- Accepts the legacy `CFO_AGENT_TOKEN` env (shared org bearer used by M5).
- Also accepts a valid per-user `cc_agent_tokens` row (M6 daemon).
- Returns {channel, current_version, min_compatible_version, release_url_template,
  platforms: {linux_x86_64: {url, sha256_url, signature_url}, ...}}.

PUT is admin-session only and audited.

Anti: session-only auth on GET is rejected (must use bearer).
Anti: invalid bearer → 401.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _reset_stores(monkeypatch):
    monkeypatch.setenv("CFO_AGENT_TOKEN", "org-shared-token")
    from cfo_web import agent_tokens, agent_release_store

    agent_tokens.set_agent_token_store(agent_tokens.InMemoryAgentTokenStore())
    agent_release_store.set_agent_release_store(
        agent_release_store.InMemoryAgentReleaseStore(),
    )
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


def _per_user_bearer(client, uid: int = 7) -> str:
    code = client.post(
        "/api/agent/connect-code",
        headers={"X-Auth-Role": "member", "X-Auth-User-Id": str(uid)},
    ).json()["code"]
    resp = client.post(
        "/api/agent/claim",
        json={"code": code, "machine_id": "mach", "machine_name": "mach"},
    )
    return resp.json()["token"]


def test_get_release_with_shared_bearer(client):
    resp = client.get(
        "/api/agent/release",
        headers={"Authorization": "Bearer org-shared-token"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["channel"] == "stable"
    assert "platforms" in body
    for p in ("linux_x86_64", "macos_arm64", "macos_x86_64", "windows_x86_64"):
        assert p in body["platforms"], f"missing platform {p}"


def test_get_release_with_per_user_bearer(client):
    token = _per_user_bearer(client, uid=7)
    resp = client.get(
        "/api/agent/release",
        headers={
            "Authorization": f"Bearer {token}",
            "X-CC-Agent-Machine-Id": "mach",
        },
    )
    assert resp.status_code == 200, resp.text


def test_get_release_rejects_session_only(client):
    """Anti: session-cookie auth alone is rejected."""
    resp = client.get("/api/agent/release", headers=_admin_headers())
    assert resp.status_code == 401, resp.text


def test_get_release_rejects_bad_bearer(client):
    resp = client.get(
        "/api/agent/release",
        headers={"Authorization": "Bearer not-a-real-token"},
    )
    assert resp.status_code == 401, resp.text


def test_put_release_admin_only(client):
    """Admin can update; member cannot."""
    body = {"current_version": "0.1.0", "min_compatible_version": "0.1.0"}
    member = client.put(
        "/api/agent/release",
        headers={"X-Auth-Role": "member", "X-Auth-User-Id": "2"},
        json=body,
    )
    assert member.status_code == 403

    admin = client.put("/api/agent/release", headers=_admin_headers(), json=body)
    assert admin.status_code == 200, admin.text
    out = admin.json()
    assert out["current_version"] == "0.1.0"
    assert out["min_compatible_version"] == "0.1.0"
    # Channel default preserved.
    assert out["channel"] == "stable"


def test_put_release_writes_audit_row(client):
    from cfo_web.audit_log import get_audit_log_store

    before = len(
        [
            r
            for r in get_audit_log_store().list_all()
            if r.action == "agent_release_config_update"
        ]
    )
    client.put(
        "/api/agent/release",
        headers=_admin_headers(),
        json={"current_version": "0.2.0"},
    )
    after = len(
        [
            r
            for r in get_audit_log_store().list_all()
            if r.action == "agent_release_config_update"
        ]
    )
    assert after == before + 1


def test_put_release_rejects_extra_fields(client):
    resp = client.put(
        "/api/agent/release",
        headers=_admin_headers(),
        json={"current_version": "0.2.0", "banana": "yes"},
    )
    assert resp.status_code == 422


def test_get_release_per_user_bearer_revoked_rejected(client):
    token = _per_user_bearer(client, uid=7)
    # Revoke the token.
    rows = client.get("/api/agent/tokens", headers=_admin_headers()).json()["tokens"]
    tid = rows[0]["id"]
    client.delete(f"/api/agent/tokens/{tid}", headers=_admin_headers())
    resp = client.get(
        "/api/agent/release",
        headers={
            "Authorization": f"Bearer {token}",
            "X-CC-Agent-Machine-Id": "mach",
        },
    )
    assert resp.status_code == 401, resp.text
