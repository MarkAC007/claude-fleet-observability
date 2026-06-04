"""M5 step 9 — POST/DELETE /api/skills/optin/{name}.

Member opts themselves in/out of a `recommended` `approved` skill. The
endpoint operates on the *session* user (X-Auth-User-Id) — a member
cannot opt another user in.
"""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    from cfo_web import skills_store

    skills_store.set_skills_store(skills_store.InMemorySkillsRegistryStore())
    skills_store.set_optins_store(skills_store.InMemorySkillOptinsStore())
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


def _user(uid: int, role: str = "member"):
    return {"X-Auth-Role": role, "X-Auth-User-Id": str(uid)}


def _seed_recommended(client):
    """Create + approve a recommended skill so opt-in is a valid action."""
    from cfo_web.skills_store import get_skills_store

    store = get_skills_store()
    s = store.upsert_bundled(
        name="pr-template",
        version="0.2.0",
        requirement="recommended",
        description="",
        manifest_json={"files": []},
    )
    return s


def test_optin_persists_per_user(client):
    _seed_recommended(client)
    r = client.post("/api/skills/optin/pr-template", headers=_user(1))
    assert r.status_code == 200, r.text
    assert r.json()["opted_in"] == ["pr-template"]
    # Idempotent.
    r2 = client.post("/api/skills/optin/pr-template", headers=_user(1))
    assert r2.json()["opted_in"] == ["pr-template"]


def test_optout_removes_only_caller(client):
    _seed_recommended(client)
    client.post("/api/skills/optin/pr-template", headers=_user(1))
    client.post("/api/skills/optin/pr-template", headers=_user(2))
    r = client.delete("/api/skills/optin/pr-template", headers=_user(1))
    assert r.status_code == 200
    # user 1 cleared
    assert client.get("/api/skills/optin", headers=_user(1)).json()["opted_in"] == []
    # user 2 untouched
    assert client.get("/api/skills/optin", headers=_user(2)).json()["opted_in"] == [
        "pr-template"
    ]


def test_optin_unknown_skill_404(client):
    r = client.post("/api/skills/optin/no-such", headers=_user(1))
    assert r.status_code == 404


def test_optin_mandatory_skill_409(client):
    """Mandatory skills are auto-deployed; opt-in is meaningless."""
    from cfo_web.skills_store import get_skills_store

    get_skills_store().upsert_bundled(
        name="security-review",
        version="1.0.0",
        requirement="mandatory",
        description="",
        manifest_json={"files": []},
    )
    r = client.post("/api/skills/optin/security-review", headers=_user(1))
    assert r.status_code == 409


def test_optin_unapproved_skill_409(client):
    """Opt-in only makes sense for approved skills — a draft has no
    deployable artefact."""
    from cfo_web.skills_store import get_skills_store

    get_skills_store().create_draft(
        name="not-approved",
        version="0.1.0",
        requirement="recommended",
        owner_user_id=1,
        description="",
        manifest_json={"files": []},
    )
    r = client.post("/api/skills/optin/not-approved", headers=_user(1))
    assert r.status_code == 409


def test_optin_requires_session_user(client):
    """No X-Auth-User-Id header (anonymous) → 401."""
    _seed_recommended(client)
    r = client.post("/api/skills/optin/pr-template", headers={"X-Auth-Role": "member"})
    assert r.status_code == 401
