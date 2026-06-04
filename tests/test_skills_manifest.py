"""M5 step 10 — GET /api/skills/manifest (load-bearing reconciler endpoint).

Bearer-auth (CFO_AGENT_TOKEN) + account_uuid|enduser_id query.

Shape:
  {
    "generated_at": "<iso>",
    "grace_days": 7,
    "skills": [
      {
        "name": "...", "version": "...", "requirement": "mandatory|recommended",
        "deprecated": false,
        "files": [{"path": "SKILL.md", "sha256": "...", "size_bytes": N, "url": "..."}],
      },
      ...
    ]
  }

Antis (verified here):
- Session cookie alone (no Authorization header) -> 401.
- Bad bearer -> 401.
- Skills past `deprecated_at + grace_days` excluded.
- Recommended skills appear only when the user has opted in.
"""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    from cfo_web import skills_store, users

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
    monkeypatch.setenv("CFO_AGENT_TOKEN", "test-agent-token")
    from cfo_web.app import app

    return TestClient(app)


# Test fixture: an active user keyed by account_uuid + a recommended skill
# the user has opted in to + a mandatory skill they should always get.
def _populate_users(uid_account_uuid="acc_01H2X3Y4Z"):
    from cfo_web.users import get_user_store

    store = get_user_store()
    # M2's user store create / get_by_account_uuid lives here.
    store.insert(
        oidc_subject="oauth-user-1",
        account_uuid=uid_account_uuid,
        enduser_id=None,
        email="alice@example.com",
        email_normalized="alice@example.com",
        display_name="Alice",
        role="member",
    )


def _seed_skills(opt_in_user_id=1):
    from cfo_web.skills_store import get_optins_store, get_skills_store

    s = get_skills_store()
    s.upsert_bundled(
        name="security-review",
        version="1.0.0",
        requirement="mandatory",
        description="",
        manifest_json={
            "files": [
                {"path": "SKILL.md", "sha256": "aaa", "size_bytes": 10},
            ]
        },
    )
    s.upsert_bundled(
        name="pr-template",
        version="0.2.0",
        requirement="recommended",
        description="",
        manifest_json={
            "files": [
                {"path": "SKILL.md", "sha256": "bbb", "size_bytes": 12},
            ]
        },
    )
    s.upsert_bundled(
        name="not-opted-in",
        version="0.1.0",
        requirement="recommended",
        description="",
        manifest_json={
            "files": [
                {"path": "SKILL.md", "sha256": "ccc", "size_bytes": 8},
            ]
        },
    )
    get_optins_store().optin(user_id=opt_in_user_id, skill_name="pr-template")


def _bearer():
    return {"Authorization": "Bearer test-agent-token"}


# ---------- happy path -------------------------------------------------------


def test_manifest_shape_mandatory_always_recommended_only_if_opted_in(client):
    _populate_users()
    _seed_skills(opt_in_user_id=1)
    r = client.get(
        "/api/skills/manifest?account_uuid=acc_01H2X3Y4Z",
        headers=_bearer(),
    )
    assert r.status_code == 200, r.text
    doc = r.json()
    assert "generated_at" in doc
    assert doc["grace_days"] == 7
    names = {s["name"] for s in doc["skills"]}
    assert names == {"security-review", "pr-template"}
    # not-opted-in absent.
    for s in doc["skills"]:
        assert s["deprecated"] is False
        for f in s["files"]:
            assert f["url"].startswith("/api/skills/content/")
            assert f["sha256"]


def test_manifest_supports_enduser_id_query(client):
    from cfo_web.users import get_user_store

    get_user_store().insert(
        oidc_subject="api-key-user-1",
        account_uuid=None,
        enduser_id="bob@acme.com",
        email="bob@acme.com",
        email_normalized="bob@acme.com",
        display_name="Bob",
        role="member",
    )
    _seed_skills(opt_in_user_id=1)  # bob is uid 1
    r = client.get(
        "/api/skills/manifest?enduser_id=bob@acme.com",
        headers=_bearer(),
    )
    assert r.status_code == 200, r.text
    names = {s["name"] for s in r.json()["skills"]}
    assert "security-review" in names


# ---------- auth -------------------------------------------------------------


def test_manifest_requires_bearer_not_session_cookie(client):
    """Anti: session cookie alone is rejected — bearer required."""
    _populate_users()
    _seed_skills(opt_in_user_id=1)
    r = client.get(
        "/api/skills/manifest?account_uuid=acc_01H2X3Y4Z",
        headers={"X-Auth-Role": "admin", "X-Auth-User-Id": "1"},
    )
    assert r.status_code == 401


def test_manifest_bad_bearer_401(client):
    _populate_users()
    _seed_skills(opt_in_user_id=1)
    r = client.get(
        "/api/skills/manifest?account_uuid=acc_01H2X3Y4Z",
        headers={"Authorization": "Bearer WRONG"},
    )
    assert r.status_code == 401


def test_manifest_missing_identity_400(client):
    r = client.get("/api/skills/manifest", headers=_bearer())
    assert r.status_code == 400


def test_manifest_unknown_account_returns_empty_no_404(client):
    """A user who is opted-out / unknown still gets mandatory skills if
    they exist, but no recommended skills. We choose 'return mandatory
    even for unknown account' for hot-cache friendliness — admins shipping
    via MDM may reconcile before first dashboard login."""
    _seed_skills(opt_in_user_id=999)  # nobody real
    r = client.get(
        "/api/skills/manifest?account_uuid=acc_NEVER_SEEN",
        headers=_bearer(),
    )
    assert r.status_code == 200
    names = {s["name"] for s in r.json()["skills"]}
    assert names == {"security-review"}  # mandatory only


# ---------- grace boundary ---------------------------------------------------


def test_deprecated_within_grace_included_with_flag(client):
    _populate_users()
    _seed_skills(opt_in_user_id=1)
    from cfo_web.skills_store import get_skills_store

    s = get_skills_store()
    pr = s.get_by_name_version("pr-template", "0.2.0")
    assert pr is not None
    # Bring to deprecated as of just now.
    s.deprecate(pr.id, actor_user_id=99)
    r = client.get(
        "/api/skills/manifest?account_uuid=acc_01H2X3Y4Z",
        headers=_bearer(),
    )
    skills = {s["name"]: s for s in r.json()["skills"]}
    assert "pr-template" in skills
    assert skills["pr-template"]["deprecated"] is True


def test_deprecated_past_grace_excluded(client, monkeypatch):
    _populate_users()
    _seed_skills(opt_in_user_id=1)
    from cfo_web.skills_store import get_skills_store

    s = get_skills_store()
    pr = s.get_by_name_version("pr-template", "0.2.0")
    s.deprecate(pr.id, actor_user_id=99)
    # Time-travel: set grace to 0 → just-now deprecation is past grace.
    monkeypatch.setenv("CFO_SKILL_GRACE_DAYS", "0")
    r = client.get(
        "/api/skills/manifest?account_uuid=acc_01H2X3Y4Z",
        headers=_bearer(),
    )
    names = {x["name"] for x in r.json()["skills"]}
    assert "pr-template" not in names
