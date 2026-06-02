"""M8 step 9 — PATCH /api/users/{id}/role.

Admin-only. Pydantic `RoleChange.role: Literal["admin","member","viewer"]`
with `extra=forbid` so anything else 422s before the handler runs.
Refuses self-role-change with 400 (anti-self-escalation). Writes
audit_log row `users.role_change` with before/after JSON.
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
    # Seed: admin user id=1, target member id=2.
    admin = user_store.insert(oidc_subject="admin", email="a@x", role="admin")
    target = user_store.insert(oidc_subject="bob", email="b@x", role="member")
    yield audit, user_store, admin, target
    audit_mod.set_audit_log_store(InMemoryAuditLogStore())
    users_mod.set_user_store(InMemoryUserStore())


def test_admin_can_change_other_users_role(stores):
    audit, store, admin, target = stores
    headers = {"x-auth-role": "admin", "x-auth-user-id": str(admin.id)}
    with TestClient(app) as c:
        r = c.patch(
            f"/api/users/{target.id}/role",
            json={"role": "admin"},
            headers=headers,
        )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == target.id
    assert body["role"] == "admin"
    assert store.get(target.id).role == "admin"


def test_audit_row_written_for_role_change(stores):
    audit, store, admin, target = stores
    headers = {"x-auth-role": "admin", "x-auth-user-id": str(admin.id)}
    with TestClient(app) as c:
        c.patch(f"/api/users/{target.id}/role", json={"role": "admin"}, headers=headers)
    rows = audit.list_all()
    assert len(rows) == 1
    row = rows[0]
    assert row.action == "users.role_change"
    assert row.actor_user_id == admin.id
    assert row.target_type == "user"
    assert row.target_id == str(target.id)
    assert row.before_json == {"role": "member"}
    assert row.after_json == {"role": "admin"}


def test_self_role_change_refused(stores):
    audit, store, admin, _ = stores
    headers = {"x-auth-role": "admin", "x-auth-user-id": str(admin.id)}
    with TestClient(app) as c:
        r = c.patch(
            f"/api/users/{admin.id}/role",
            json={"role": "viewer"},
            headers=headers,
        )
    assert r.status_code == 400
    assert "own" in r.json()["detail"].lower()
    # No audit row written for the rejected request.
    assert audit.list_all() == []


def test_invalid_role_is_422(stores):
    _audit, _store, admin, target = stores
    headers = {"x-auth-role": "admin", "x-auth-user-id": str(admin.id)}
    with TestClient(app) as c:
        r = c.patch(
            f"/api/users/{target.id}/role",
            json={"role": "superadmin"},
            headers=headers,
        )
    assert r.status_code == 422


def test_extra_key_is_422(stores):
    _audit, _store, admin, target = stores
    headers = {"x-auth-role": "admin", "x-auth-user-id": str(admin.id)}
    with TestClient(app) as c:
        r = c.patch(
            f"/api/users/{target.id}/role",
            json={"role": "viewer", "bogus": True},
            headers=headers,
        )
    assert r.status_code == 422


def test_member_cannot_change_role(stores):
    _audit, _store, _admin, target = stores
    headers = {"x-auth-role": "member", "x-auth-user-id": str(target.id)}
    with TestClient(app) as c:
        r = c.patch(
            f"/api/users/{target.id}/role",
            json={"role": "admin"},
            headers=headers,
        )
    assert r.status_code == 403


def test_unknown_user_id_is_404(stores):
    _audit, _store, admin, _ = stores
    headers = {"x-auth-role": "admin", "x-auth-user-id": str(admin.id)}
    with TestClient(app) as c:
        r = c.patch(
            "/api/users/999/role",
            json={"role": "admin"},
            headers=headers,
        )
    assert r.status_code == 404


def test_request_body_actor_user_id_is_ignored(stores):
    """Anti-spoofing: actor_user_id comes ONLY from X-Auth-User-Id."""
    audit, _store, admin, target = stores
    headers = {"x-auth-role": "admin", "x-auth-user-id": str(admin.id)}
    with TestClient(app) as c:
        c.patch(
            f"/api/users/{target.id}/role",
            json={"role": "admin", "actor_user_id": 999},
            headers=headers,
        )
    # Either 422 (extra key rejected) — that's fine — OR the row was
    # written with actor_user_id=admin.id, not 999. Both are good.
    rows = audit.list_all()
    if rows:
        assert rows[0].actor_user_id == admin.id
