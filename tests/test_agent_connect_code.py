"""M6 step 4 — POST /api/agent/connect-code.

Session-authed (any role); issues a single-use OTC for the calling user.
Response: {code, expires_at, ttl_seconds}.

Anti: unauthenticated calls return 401. Bodies are empty (no body
parameters required); future extra-fields must be rejected.
"""

from __future__ import annotations

import pytest
import re
from fastapi.testclient import TestClient

from cfo_web.agent_tokens import OTC_CHARSET, OTC_LEN


@pytest.fixture(autouse=True)
def _reset_stores(monkeypatch):
    from cfo_web import agent_tokens, agent_release_store

    agent_tokens.set_agent_token_store(agent_tokens.InMemoryAgentTokenStore())
    agent_release_store.set_agent_release_store(
        agent_release_store.InMemoryAgentReleaseStore(),
    )
    yield
    agent_tokens.set_agent_token_store(agent_tokens.InMemoryAgentTokenStore())
    agent_release_store.set_agent_release_store(
        agent_release_store.InMemoryAgentReleaseStore(),
    )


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


def test_connect_code_issued_to_authenticated_user(client):
    resp = client.post("/api/agent/connect-code", headers=_member_headers(7))
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert "code" in body
    code = body["code"]
    assert len(code) == OTC_LEN
    assert re.fullmatch(rf"[{OTC_CHARSET}]+", code), (
        f"OTC must be drawn from {OTC_CHARSET}, got {code!r}"
    )
    assert "expires_at" in body
    assert "ttl_seconds" in body
    assert body["ttl_seconds"] > 0

    # OTC actually stored for user 7.
    from cfo_web.agent_tokens import get_agent_token_store

    store = get_agent_token_store()
    assert len(store._claim_rows) == 1
    row = next(iter(store._claim_rows.values()))
    assert row.user_id == 7


def test_connect_code_rejects_unauthenticated(client):
    resp = client.post("/api/agent/connect-code")
    assert resp.status_code == 401, resp.text


def test_connect_code_writes_audit_row(client):
    from cfo_web.audit_log import get_audit_log_store

    before = list(get_audit_log_store().list_all())
    resp = client.post("/api/agent/connect-code", headers=_member_headers(7))
    assert resp.status_code == 201
    after = list(get_audit_log_store().list_all())
    issued = [r for r in after if r.action == "agent_claim_code_issue"]
    assert (
        len(issued)
        == len(before)
        + len([r for r in before if r.action == "agent_claim_code_issue"])
        + 1
        or len(issued) >= 1
    )
    row = issued[-1]
    assert row.actor_user_id == 7


def test_connect_code_rejects_body_extra_fields(client):
    resp = client.post(
        "/api/agent/connect-code",
        headers=_member_headers(7),
        json={"banana": "yes"},
    )
    assert resp.status_code == 422, resp.text
