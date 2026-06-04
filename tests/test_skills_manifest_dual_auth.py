"""M6 step 8 — dual-path bearer on GET /api/skills/manifest.

The endpoint accepts EITHER:
- The legacy `CFO_AGENT_TOKEN` env (shared org bearer) + explicit
  account_uuid/enduser_id query param (M5 behaviour).
- A valid per-user `cc_agent_tokens` row; identity comes from the row.

Anti: per-user bearer + mismatching account_uuid query param → 400 (fail loud,
no silent override).
Anti: revoked per-user bearer → 401.
Anti: last_seen_at is updated ONLY on the per-user path (not the shared one).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _reset_stores(monkeypatch):
    monkeypatch.setenv("CFO_AGENT_TOKEN", "org-shared-token")
    from cfo_web import agent_tokens, skills_store, users

    agent_tokens.set_agent_token_store(agent_tokens.InMemoryAgentTokenStore())
    skills_store.set_skills_store(skills_store.InMemorySkillsRegistryStore())
    skills_store.set_optins_store(skills_store.InMemorySkillOptinsStore())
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


def _admin_headers(uid: int = 999):
    return {"X-Auth-Role": "admin", "X-Auth-User-Id": str(uid)}


def _seed_user(account_uuid: str | None = None, enduser_id: str | None = None) -> int:
    from cfo_web.users import get_user_store

    store = get_user_store()
    label = account_uuid or enduser_id or "user"
    row = store.insert(
        oidc_subject=f"sub-{label}",
        account_uuid=account_uuid,
        enduser_id=enduser_id,
        email=f"{label}@example.com",
        email_normalized=f"{label}@example.com",
        display_name=str(label),
        role="member",
    )
    return row.id


def _issue_bearer(client, uid: int, machine_id: str = "mach") -> str:
    code = client.post(
        "/api/agent/connect-code",
        headers={"X-Auth-Role": "member", "X-Auth-User-Id": str(uid)},
    ).json()["code"]
    return client.post(
        "/api/agent/claim",
        json={"code": code, "machine_id": machine_id, "machine_name": machine_id},
    ).json()["token"]


def test_legacy_shared_bearer_still_works(client):
    _seed_user(account_uuid="acc-7")
    resp = client.get(
        "/api/skills/manifest?account_uuid=acc-7",
        headers={"Authorization": "Bearer org-shared-token"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "skills" in body


def test_per_user_bearer_without_query_resolves_user(client):
    uid = _seed_user(account_uuid="acc-7")
    token = _issue_bearer(client, uid=uid)
    resp = client.get(
        "/api/skills/manifest",
        headers={
            "Authorization": f"Bearer {token}",
            "X-CC-Agent-Machine-Id": "mach",
        },
    )
    assert resp.status_code == 200, resp.text


def test_per_user_bearer_with_mismatching_account_uuid_400(client):
    uid7 = _seed_user(account_uuid="acc-7")
    _seed_user(account_uuid="acc-8")
    token = _issue_bearer(client, uid=uid7)
    resp = client.get(
        "/api/skills/manifest?account_uuid=acc-8",
        headers={
            "Authorization": f"Bearer {token}",
            "X-CC-Agent-Machine-Id": "mach",
        },
    )
    assert resp.status_code == 400, resp.text


def test_per_user_bearer_with_matching_account_uuid_ok(client):
    uid = _seed_user(account_uuid="acc-7")
    token = _issue_bearer(client, uid=uid)
    resp = client.get(
        "/api/skills/manifest?account_uuid=acc-7",
        headers={
            "Authorization": f"Bearer {token}",
            "X-CC-Agent-Machine-Id": "mach",
        },
    )
    assert resp.status_code == 200, resp.text


def test_revoked_per_user_bearer_rejected(client):
    uid = _seed_user(account_uuid="acc-7")
    token = _issue_bearer(client, uid=uid)
    rows = client.get("/api/agent/tokens", headers=_admin_headers()).json()["tokens"]
    tid = rows[0]["id"]
    client.delete(f"/api/agent/tokens/{tid}", headers=_admin_headers())
    resp = client.get(
        "/api/skills/manifest",
        headers={
            "Authorization": f"Bearer {token}",
            "X-CC-Agent-Machine-Id": "mach",
        },
    )
    assert resp.status_code == 401, resp.text


def test_per_user_bearer_updates_last_seen(client):
    uid = _seed_user(account_uuid="acc-7")
    token = _issue_bearer(client, uid=uid)
    rows_before = client.get("/api/agent/tokens", headers=_admin_headers()).json()[
        "tokens"
    ]
    assert rows_before[0]["last_seen_at"] is None
    resp = client.get(
        "/api/skills/manifest",
        headers={
            "Authorization": f"Bearer {token}",
            "X-CC-Agent-Machine-Id": "mach",
        },
    )
    assert resp.status_code == 200
    rows_after = client.get("/api/agent/tokens", headers=_admin_headers()).json()[
        "tokens"
    ]
    assert rows_after[0]["last_seen_at"] is not None


def test_shared_bearer_does_not_update_any_token_last_seen(client):
    uid = _seed_user(account_uuid="acc-7")
    _issue_bearer(client, uid=uid)  # establish a row to check
    rows_before = client.get("/api/agent/tokens", headers=_admin_headers()).json()[
        "tokens"
    ]
    assert rows_before[0]["last_seen_at"] is None
    client.get(
        "/api/skills/manifest?account_uuid=acc-7",
        headers={"Authorization": "Bearer org-shared-token"},
    )
    rows_after = client.get("/api/agent/tokens", headers=_admin_headers()).json()[
        "tokens"
    ]
    assert rows_after[0]["last_seen_at"] is None
