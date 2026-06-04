"""M6 step 5 — POST /api/agent/claim.

The agent's OTC → bearer exchange. Public endpoint (no session, no admin
bearer) — the OTC IS the credential, single-use.

Anti: extra body fields rejected; expired / claimed / unknown OTCs → 410 or
400 (never 200); audit row contains user_id + machine_id, never the token
plaintext.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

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


def _member_headers(uid: int = 7) -> dict:
    return {"X-Auth-Role": "member", "X-Auth-User-Id": str(uid)}


def _issue_code(client, uid: int = 7) -> str:
    resp = client.post("/api/agent/connect-code", headers=_member_headers(uid))
    assert resp.status_code == 201, resp.text
    return resp.json()["code"]


def test_claim_exchanges_otc_for_token(client):
    code = _issue_code(client, uid=7)
    resp = client.post(
        "/api/agent/claim",
        json={"code": code, "machine_id": "mach-A", "machine_name": "alice's mbp"},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert "token" in body
    assert body["machine_id"] == "mach-A"
    # Token row landed in the store.
    from cfo_web.agent_tokens import get_agent_token_store

    store = get_agent_token_store()
    row = store.lookup_token(body["token"])
    assert row is not None
    assert row.user_id == 7
    assert row.machine_id == "mach-A"


def test_claim_unknown_code_returns_400(client):
    resp = client.post(
        "/api/agent/claim",
        json={"code": "ZZZZZZZZ", "machine_id": "m", "machine_name": "x"},
    )
    assert resp.status_code == 400, resp.text


def test_claim_already_claimed_returns_410(client):
    code = _issue_code(client)
    client.post(
        "/api/agent/claim",
        json={"code": code, "machine_id": "m", "machine_name": "x"},
    )
    second = client.post(
        "/api/agent/claim",
        json={"code": code, "machine_id": "m", "machine_name": "x"},
    )
    assert second.status_code == 410, second.text


def test_claim_expired_returns_410(client, monkeypatch):
    code = _issue_code(client)
    # Force expiry by mutating the underlying claim row.
    from cfo_web.agent_tokens import get_agent_token_store

    store = get_agent_token_store()
    row = next(iter(store._claim_rows.values()))
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    resp = client.post(
        "/api/agent/claim",
        json={"code": code, "machine_id": "m", "machine_name": "x"},
    )
    assert resp.status_code == 410, resp.text


def test_claim_writes_audit_row_without_plaintext(client):
    from cfo_web.audit_log import get_audit_log_store

    code = _issue_code(client, uid=7)
    resp = client.post(
        "/api/agent/claim",
        json={"code": code, "machine_id": "mach-A", "machine_name": "alice's mbp"},
    )
    assert resp.status_code == 201
    token = resp.json()["token"]
    issues = [
        r for r in get_audit_log_store().list_all() if r.action == "agent_token_issue"
    ]
    assert issues, "audit row missing for agent_token_issue"
    audit = issues[-1]
    # Plaintext token MUST NOT appear anywhere in the audit row's payload.
    for blob in (audit.before_json, audit.after_json):
        assert token not in str(blob), "audit row leaked plaintext token"


def test_claim_rejects_body_extra_field(client):
    code = _issue_code(client)
    resp = client.post(
        "/api/agent/claim",
        json={
            "code": code,
            "machine_id": "m",
            "machine_name": "x",
            "extra": "nope",
        },
    )
    assert resp.status_code == 422, resp.text


def test_claim_requires_no_auth(client):
    """The OTC IS the credential — no X-Auth headers should be required."""
    code = _issue_code(client)
    resp = client.post(
        "/api/agent/claim",
        json={"code": code, "machine_id": "m", "machine_name": "x"},
    )
    assert resp.status_code == 201
