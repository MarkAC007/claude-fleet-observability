"""M5 step 7 — lifecycle transition endpoints (submit/approve/reject/deprecate).

Every transition writes an audit_log row with before/after JSON. Admin-only.
Illegal transitions return 409.
"""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _reset_stores(monkeypatch):
    from cfo_web import skills_store, audit_log

    skills_store.set_skills_store(skills_store.InMemorySkillsRegistryStore())
    audit_log.set_audit_log_store(audit_log.InMemoryAuditLogStore())
    yield
    skills_store.set_skills_store(skills_store.InMemorySkillsRegistryStore())
    audit_log.set_audit_log_store(audit_log.InMemoryAuditLogStore())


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


def _admin():
    return {"X-Auth-Role": "admin", "X-Auth-User-Id": "99"}


def _member():
    return {"X-Auth-Role": "member", "X-Auth-User-Id": "2"}


def _post_draft(client):
    r = client.post(
        "/api/skills/registry",
        json={
            "name": "x",
            "version": "1.0.0",
            "requirement": "recommended",
            "description": "",
        },
        headers=_admin(),
    )
    assert r.status_code == 201
    return r.json()["id"]


def test_full_lifecycle_draft_review_approved_deprecated(client):
    sid = _post_draft(client)
    for action, expect_status in [
        ("submit", "review"),
        ("approve", "approved"),
        ("deprecate", "deprecated"),
    ]:
        r = client.post(
            f"/api/skills/registry/{sid}/{action}", json={}, headers=_admin()
        )
        assert r.status_code == 200, f"{action}: {r.text}"
        assert r.json()["status"] == expect_status


def test_rejection_writes_reason_and_returns_to_draft(client):
    sid = _post_draft(client)
    client.post(f"/api/skills/registry/{sid}/submit", json={}, headers=_admin())
    r = client.post(
        f"/api/skills/registry/{sid}/reject",
        json={"reason": "doesn't follow policy"},
        headers=_admin(),
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "rejected"
    assert body["rejection_reason"] == "doesn't follow policy"
    # back to draft via revise.
    r = client.post(f"/api/skills/registry/{sid}/revise", json={}, headers=_admin())
    assert r.status_code == 200
    assert r.json()["status"] == "draft"


def test_reject_requires_reason_string(client):
    sid = _post_draft(client)
    client.post(f"/api/skills/registry/{sid}/submit", json={}, headers=_admin())
    r = client.post(f"/api/skills/registry/{sid}/reject", json={}, headers=_admin())
    assert r.status_code == 422


def test_illegal_transition_returns_409(client):
    sid = _post_draft(client)
    # draft -> approved is illegal
    r = client.post(f"/api/skills/registry/{sid}/approve", json={}, headers=_admin())
    assert r.status_code == 409


def test_non_admin_403_on_every_transition(client):
    sid = _post_draft(client)
    for action in ("submit", "approve", "reject", "revise", "deprecate"):
        r = client.post(
            f"/api/skills/registry/{sid}/{action}",
            json={"reason": "n/a"},
            headers=_member(),
        )
        assert r.status_code == 403, f"{action} via member should be 403"


def test_audit_log_row_per_transition_with_before_after(client):
    from cfo_web.audit_log import get_audit_log_store

    sid = _post_draft(client)
    client.post(f"/api/skills/registry/{sid}/submit", json={}, headers=_admin())
    client.post(f"/api/skills/registry/{sid}/approve", json={}, headers=_admin())

    rows = get_audit_log_store().list_all()
    actions = [r.action for r in rows]
    # submit + approve audited (the initial POST creates a draft and is also audited).
    assert "skills_registry.submit" in actions
    assert "skills_registry.approve" in actions
    approve_row = next(r for r in rows if r.action == "skills_registry.approve")
    assert approve_row.actor_user_id == 99
    assert approve_row.target_type == "skills_registry"
    assert approve_row.target_id == str(sid)
    assert approve_row.before_json["status"] == "review"
    assert approve_row.after_json["status"] == "approved"


def test_missing_skill_id_returns_404(client):
    r = client.post("/api/skills/registry/9999/submit", json={}, headers=_admin())
    assert r.status_code == 404
