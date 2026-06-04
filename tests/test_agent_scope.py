"""M6 anti — cc-agent per-user bearer is scoped to the agent surfaces only.

DoD anti: the per-user bearer MUST NOT be accepted by:
- /api/users/...
- /api/skills/registry/*    (CRUD)
- /api/mcp/allowlist/...
- panel endpoints (/api/summary, /api/sessions, etc.)

It IS accepted by:
- /api/skills/manifest        (M5 contract preserved + per-user path added)
- /api/skills/content/...     (same bearer)
- /api/agent/release          (release pointer)

This guards against accidentally widening the agent's privilege surface.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _reset_stores(monkeypatch):
    monkeypatch.setenv("CFO_AGENT_TOKEN", "org-shared-token")
    from cfo_web import agent_tokens, users, skills_store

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


def _bearer(client, machine_id: str = "mach") -> str:
    from cfo_web.users import get_user_store

    uid = (
        get_user_store()
        .insert(
            oidc_subject="sub-x",
            account_uuid="acc-x",
            email="x@example.com",
            email_normalized="x@example.com",
            display_name="x",
            role="member",
        )
        .id
    )
    code = client.post(
        "/api/agent/connect-code",
        headers={"X-Auth-Role": "member", "X-Auth-User-Id": str(uid)},
    ).json()["code"]
    return client.post(
        "/api/agent/claim",
        json={"code": code, "machine_id": machine_id, "machine_name": machine_id},
    ).json()["token"]


@pytest.mark.parametrize(
    "path,method,body",
    [
        (
            "/api/skills/registry",
            "POST",
            {"name": "x", "version": "1.0", "requirement": "mandatory"},
        ),
        ("/api/skills/registry/1/approve", "POST", {}),
        ("/api/skills/registry/1/deprecate", "POST", {}),
        ("/api/mcp/allowlist", "POST", {"server_name": "x", "allowed": True}),
    ],
)
def test_per_user_bearer_cannot_perform_admin_mutations(client, path, method, body):
    """Anti: a per-user bearer must NOT grant admin privilege to mutating
    dashboard endpoints. Sending it as Authorization MUST NOT bypass the
    role gate."""
    token = _bearer(client)
    headers = {
        "Authorization": f"Bearer {token}",
        "X-CC-Agent-Machine-Id": "mach",
        # NOTE: deliberately NOT setting X-Auth-Role / X-Auth-User-Id
        # because the bearer is the only credential the agent ever carries.
    }
    resp = client.request(method, path, headers=headers, json=body)
    # The endpoint must reject — either 401 (no session) or 403 (not admin).
    # What it MUST NOT do is succeed.
    assert resp.status_code in (401, 403, 404, 422), (
        f"{method} {path} unexpectedly accepted a per-user bearer "
        f"(status {resp.status_code} — admin-only mutation must reject)"
    )
    # Specifically reject 200/201.
    assert resp.status_code not in (
        200,
        201,
    ), f"{method} {path} returned success for an agent-bearer-only request"


def test_per_user_bearer_does_NOT_appear_as_admin_role_header(client):
    """Belt-and-braces: the bearer auth path never injects X-Auth-Role
    into the request — that's Caddy's job and Caddy doesn't see the
    bearer."""

    token = _bearer(client)
    # Admin mutation with the bearer but no X-Auth-Role header.
    resp = client.post(
        "/api/skills/registry",
        headers={
            "Authorization": f"Bearer {token}",
            "X-CC-Agent-Machine-Id": "mach",
        },
        json={"name": "x", "version": "1.0", "requirement": "mandatory"},
    )
    assert resp.status_code == 403, resp.text
