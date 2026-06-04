"""M6 step 9 — machine-id verification on per-user bearer.

Every per-user bearer call MUST carry `X-CC-Agent-Machine-Id` matching the
token row's stored machine_id. Missing or mismatching → 401 + audit row
`agent_token_machine_mismatch`.

Shared-bearer requests are unaffected (no machine binding on the M5 path).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _reset_stores(monkeypatch):
    monkeypatch.setenv("CFO_AGENT_TOKEN", "org-shared-token")
    from cfo_web import agent_tokens, users

    agent_tokens.set_agent_token_store(agent_tokens.InMemoryAgentTokenStore())
    users.set_user_store(users.InMemoryUserStore())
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


def _seed_user(account_uuid: str) -> int:
    from cfo_web.users import get_user_store

    return (
        get_user_store()
        .insert(
            oidc_subject=f"sub-{account_uuid}",
            account_uuid=account_uuid,
            enduser_id=None,
            email=f"{account_uuid}@example.com",
            email_normalized=f"{account_uuid}@example.com",
            display_name=account_uuid,
            role="member",
        )
        .id
    )


def _issue_bearer(client, uid: int, machine_id: str) -> str:
    code = client.post(
        "/api/agent/connect-code",
        headers={"X-Auth-Role": "member", "X-Auth-User-Id": str(uid)},
    ).json()["code"]
    return client.post(
        "/api/agent/claim",
        json={"code": code, "machine_id": machine_id, "machine_name": machine_id},
    ).json()["token"]


def test_matching_machine_id_passes(client):
    uid = _seed_user("acc-7")
    token = _issue_bearer(client, uid, "mach-A")
    resp = client.get(
        "/api/skills/manifest",
        headers={
            "Authorization": f"Bearer {token}",
            "X-CC-Agent-Machine-Id": "mach-A",
        },
    )
    assert resp.status_code == 200, resp.text


def test_missing_machine_id_rejected(client):
    uid = _seed_user("acc-7")
    token = _issue_bearer(client, uid, "mach-A")
    resp = client.get(
        "/api/skills/manifest",
        headers={"Authorization": f"Bearer {token}"},  # no machine-id header
    )
    assert resp.status_code == 401, resp.text


def test_mismatching_machine_id_rejected_with_audit(client):
    from cfo_web.audit_log import get_audit_log_store

    uid = _seed_user("acc-7")
    token = _issue_bearer(client, uid, "mach-A")
    before = len(
        [
            r
            for r in get_audit_log_store().list_all()
            if r.action == "agent_token_machine_mismatch"
        ]
    )
    resp = client.get(
        "/api/skills/manifest",
        headers={
            "Authorization": f"Bearer {token}",
            "X-CC-Agent-Machine-Id": "mach-B",  # wrong
        },
    )
    assert resp.status_code == 401, resp.text
    after = len(
        [
            r
            for r in get_audit_log_store().list_all()
            if r.action == "agent_token_machine_mismatch"
        ]
    )
    assert after == before + 1


def test_shared_bearer_does_not_require_machine_id(client):
    _seed_user("acc-7")
    resp = client.get(
        "/api/skills/manifest?account_uuid=acc-7",
        headers={"Authorization": "Bearer org-shared-token"},
    )
    assert resp.status_code == 200, resp.text
