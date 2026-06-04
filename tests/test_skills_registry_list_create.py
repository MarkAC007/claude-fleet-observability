"""M5 step 6 — GET + POST /api/skills/registry.

DESIGN §7 visibility/edit rules:
- Admin sees every status. Member/viewer see only `approved` rows + their
  own `draft` opt-ins (in M5 there's no user-upload path so members never
  own drafts; the rule is still encoded for forward-compat).
- POST creates a draft (admin-only in M5; member-uploads land in M6).

Antis:
- `extra='forbid'` rejects any `signature` / `status` / `id` field in the
  POST body — the signature column stays NULL in M5 (cosign signing is M6),
  status is forced to 'draft' by the handler, and ids are server-generated.
- Members/viewers MUST NOT see draft/rejected rows.
"""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _reset_skills_store(monkeypatch):
    """Each test gets a fresh in-memory registry. The store singleton is
    module-level; tests swap a new InMemory in to keep them isolated."""
    from cfo_web import skills_store

    fresh = skills_store.InMemorySkillsRegistryStore()
    skills_store.set_skills_store(fresh)
    yield
    skills_store.set_skills_store(skills_store.InMemorySkillsRegistryStore())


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


def _admin_headers():
    return {"X-Auth-Role": "admin", "X-Auth-User-Id": "1"}


def _member_headers():
    return {"X-Auth-Role": "member", "X-Auth-User-Id": "2"}


# ---------- POST /api/skills/registry --------------------------------------


def test_post_creates_draft_admin_only(client):
    body = {
        "name": "review-helper",
        "version": "0.1.0",
        "requirement": "recommended",
        "description": "code review helper",
    }
    r = client.post("/api/skills/registry", json=body, headers=_admin_headers())
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["status"] == "draft"
    assert data["source"] == "uploaded"
    assert data["name"] == "review-helper"
    assert data["requirement"] == "recommended"
    assert "id" in data


def test_post_member_403(client):
    body = {
        "name": "x",
        "version": "1.0.0",
        "requirement": "mandatory",
        "description": "",
    }
    r = client.post("/api/skills/registry", json=body, headers=_member_headers())
    assert r.status_code == 403


def test_post_rejects_extra_fields_signature_status_id(client):
    """Anti: extra='forbid' keeps cosign signing out of M5 and prevents
    client-controlled lifecycle injection."""
    for extra in [
        {"signature": "cosign-sig-here"},
        {"status": "approved"},
        {"id": 99},
        {"approved_at": "2026-01-01T00:00:00Z"},
    ]:
        body = {
            "name": "x",
            "version": "1.0.0",
            "requirement": "mandatory",
            "description": "",
            **extra,
        }
        r = client.post("/api/skills/registry", json=body, headers=_admin_headers())
        assert r.status_code == 422, f"extra={extra} should be rejected: {r.text}"


def test_post_validates_requirement_enum(client):
    body = {"name": "x", "version": "1.0.0", "requirement": "weird", "description": ""}
    r = client.post("/api/skills/registry", json=body, headers=_admin_headers())
    assert r.status_code == 422


# ---------- GET /api/skills/registry ---------------------------------------


def _seed_three(store):
    store.upsert_bundled(
        name="security-review",
        version="1.0.0",
        requirement="mandatory",
        description="bundled",
        manifest_json={"files": []},
    )
    d = store.create_draft(
        name="draft-skill",
        version="0.1.0",
        requirement="recommended",
        owner_user_id=1,
        description="",
        manifest_json={"files": []},
    )
    r = store.create_draft(
        name="rejected-skill",
        version="0.1.0",
        requirement="recommended",
        owner_user_id=1,
        description="",
        manifest_json={"files": []},
    )
    r = store.submit(r.id, actor_user_id=1)
    store.reject(r.id, actor_user_id=99, reason="no")
    return d


def test_get_admin_sees_every_status(client):
    from cfo_web.skills_store import get_skills_store

    _seed_three(get_skills_store())
    r = client.get("/api/skills/registry", headers=_admin_headers())
    assert r.status_code == 200
    names = {s["name"] for s in r.json()["skills"]}
    assert names == {"security-review", "draft-skill", "rejected-skill"}


def test_get_member_only_sees_approved(client):
    """Anti: member/viewer MUST NOT see draft/rejected rows."""
    from cfo_web.skills_store import get_skills_store

    _seed_three(get_skills_store())
    r = client.get("/api/skills/registry", headers=_member_headers())
    assert r.status_code == 200
    names = {s["name"] for s in r.json()["skills"]}
    assert names == {"security-review"}
    # belt-and-braces: no draft/rejected
    for s in r.json()["skills"]:
        assert s["status"] == "approved"


def test_get_filter_by_status(client):
    from cfo_web.skills_store import get_skills_store

    _seed_three(get_skills_store())
    r = client.get("/api/skills/registry?status=draft", headers=_admin_headers())
    assert r.status_code == 200
    names = {s["name"] for s in r.json()["skills"]}
    assert names == {"draft-skill"}


def test_post_response_signature_field_is_null(client):
    """Anti: M5 never sets signature; the field on the response stays null."""
    body = {
        "name": "a",
        "version": "1.0.0",
        "requirement": "mandatory",
        "description": "",
    }
    r = client.post("/api/skills/registry", json=body, headers=_admin_headers())
    assert r.status_code == 201
    assert r.json()["signature"] is None
