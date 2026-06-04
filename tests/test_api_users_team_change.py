"""PR #3 — PATCH /api/users/{id}/team and GET /api/users/teams.

Admin tags any user with a free-text team. Filters resolve `?team=foo`
through users.team to a set of account_uuids/enduser_ids. Team changes
are audited.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from cfo_web import audit_log as audit_mod
from cfo_web import users as users_mod
from cfo_web.audit_log import InMemoryAuditLogStore
from cfo_web.users import InMemoryUserStore
from cfo_web.app import app


@pytest.fixture
def stores():
    audit = InMemoryAuditLogStore()
    user_store = InMemoryUserStore()
    audit_mod.set_audit_log_store(audit)
    users_mod.set_user_store(user_store)
    admin = user_store.insert(oidc_subject="admin", email="a@x", role="admin")
    target = user_store.insert(oidc_subject="bob", email="b@x", role="member")
    yield audit, user_store, admin, target
    audit_mod.set_audit_log_store(InMemoryAuditLogStore())
    users_mod.set_user_store(InMemoryUserStore())


def test_admin_can_set_team(stores):
    audit, store, admin, target = stores
    headers = {"x-auth-role": "admin", "x-auth-user-id": str(admin.id)}
    with TestClient(app) as c:
        r = c.patch(
            f"/api/users/{target.id}/team",
            json={"team": "platform"},
            headers=headers,
        )
    assert r.status_code == 200, r.text
    assert r.json()["team"] == "platform"
    assert store.get(target.id).team == "platform"


def test_team_change_is_audited(stores):
    audit, store, admin, target = stores
    store.update_team(target.id, "old-team")
    headers = {"x-auth-role": "admin", "x-auth-user-id": str(admin.id)}
    with TestClient(app) as c:
        c.patch(
            f"/api/users/{target.id}/team",
            json={"team": "engineering"},
            headers=headers,
        )
    rows = audit.list_all()
    assert any(
        r.action == "users.team_change"
        and r.actor_user_id == admin.id
        and r.target_id == str(target.id)
        and r.before_json == {"team": "old-team"}
        and r.after_json == {"team": "engineering"}
        for r in rows
    )


def test_null_team_clears_tag(stores):
    audit, store, admin, target = stores
    store.update_team(target.id, "to-remove")
    headers = {"x-auth-role": "admin", "x-auth-user-id": str(admin.id)}
    with TestClient(app) as c:
        r = c.patch(
            f"/api/users/{target.id}/team",
            json={"team": None},
            headers=headers,
        )
    assert r.status_code == 200, r.text
    assert r.json()["team"] is None
    assert store.get(target.id).team is None


def test_empty_string_team_clears_tag(stores):
    """The UI sends `""` when the operator clears the input; treat the
    same as null so we never end up with empty-string team that won't
    match any filter."""
    audit, store, admin, target = stores
    store.update_team(target.id, "to-remove")
    headers = {"x-auth-role": "admin", "x-auth-user-id": str(admin.id)}
    with TestClient(app) as c:
        r = c.patch(
            f"/api/users/{target.id}/team",
            json={"team": ""},
            headers=headers,
        )
    assert r.status_code == 200, r.text
    assert r.json()["team"] is None


def test_team_too_long_rejected(stores):
    audit, store, admin, target = stores
    headers = {"x-auth-role": "admin", "x-auth-user-id": str(admin.id)}
    with TestClient(app) as c:
        r = c.patch(
            f"/api/users/{target.id}/team",
            json={"team": "x" * 65},
            headers=headers,
        )
    assert r.status_code == 400


def test_non_admin_cannot_set_team(stores):
    audit, store, admin, target = stores
    with TestClient(app) as c:
        r = c.patch(
            f"/api/users/{target.id}/team",
            json={"team": "engineering"},
            headers={"x-auth-role": "member", "x-auth-user-id": "999"},
        )
    assert r.status_code == 403


def test_set_team_for_missing_user_404(stores):
    audit, store, admin, _ = stores
    headers = {"x-auth-role": "admin", "x-auth-user-id": str(admin.id)}
    with TestClient(app) as c:
        r = c.patch(
            "/api/users/9999/team",
            json={"team": "engineering"},
            headers=headers,
        )
    assert r.status_code == 404


def test_extra_fields_rejected(stores):
    audit, store, admin, target = stores
    headers = {"x-auth-role": "admin", "x-auth-user-id": str(admin.id)}
    with TestClient(app) as c:
        r = c.patch(
            f"/api/users/{target.id}/team",
            json={"team": "platform", "role": "admin"},
            headers=headers,
        )
    assert r.status_code == 422


def test_list_teams_returns_distinct_tags(stores):
    audit, store, admin, target = stores
    # Add a third user and tag a couple, leaving one untagged.
    third = store.insert(oidc_subject="c", email="c@x", role="member")
    store.update_team(target.id, "engineering")
    store.update_team(third.id, "platform")
    headers = {"x-auth-role": "admin", "x-auth-user-id": str(admin.id)}
    with TestClient(app) as c:
        r = c.get("/api/users/teams", headers=headers)
    assert r.status_code == 200
    assert r.json() == {"teams": ["engineering", "platform"]}


def test_list_teams_admin_only(stores):
    audit, store, admin, target = stores
    with TestClient(app) as c:
        r = c.get(
            "/api/users/teams",
            headers={"x-auth-role": "member", "x-auth-user-id": "999"},
        )
    assert r.status_code == 403


def test_list_users_includes_team_field(stores):
    """Existing /api/users listing must surface the team column so the
    admin UI can render it without an extra round-trip."""
    audit, store, admin, target = stores
    store.update_team(target.id, "engineering")
    headers = {"x-auth-role": "admin", "x-auth-user-id": str(admin.id)}
    with TestClient(app) as c:
        r = c.get("/api/users", headers=headers)
    assert r.status_code == 200
    rows = r.json()["rows"]
    by_id = {row["id"]: row for row in rows}
    assert by_id[target.id]["team"] == "engineering"
    assert by_id[admin.id]["team"] is None
