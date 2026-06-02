"""M8 step 10 — GET /api/users (admin-only) lists users for the SPA's
actor selector. Capped at 500 rows (DESIGN §12 single-host scale).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from cfo_web import users as users_mod
from cfo_web.app import app
from cfo_web.users import InMemoryUserStore


@pytest.fixture
def seeded_users():
    store = InMemoryUserStore()
    users_mod.set_user_store(store)
    store.insert(oidc_subject="admin", email="a@x", display_name="Admin", role="admin")
    store.insert(oidc_subject="bob", email="b@x", display_name="Bob", role="member")
    store.insert(oidc_subject="cat", email="c@x", display_name="Cat", role="viewer")
    yield store
    users_mod.set_user_store(InMemoryUserStore())


def test_admin_can_list_users(seeded_users):
    headers = {"x-auth-role": "admin", "x-auth-user-id": "1"}
    with TestClient(app) as c:
        r = c.get("/api/users", headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 3
    ids = [row["id"] for row in body["rows"]]
    assert ids == [1, 2, 3]
    # display_name + email present.
    names = [row["display_name"] for row in body["rows"]]
    assert names == ["Admin", "Bob", "Cat"]


def test_list_users_does_not_leak_oidc_subject(seeded_users):
    headers = {"x-auth-role": "admin", "x-auth-user-id": "1"}
    with TestClient(app) as c:
        r = c.get("/api/users", headers=headers)
    body = r.json()
    for row in body["rows"]:
        assert "oidc_subject" not in row


@pytest.mark.parametrize("role", ["viewer", "member"])
def test_non_admin_cannot_list_users(seeded_users, role):
    headers = {"x-auth-role": role, "x-auth-user-id": "2"}
    with TestClient(app) as c:
        r = c.get("/api/users", headers=headers)
    assert r.status_code == 403


def test_role_column_present(seeded_users):
    headers = {"x-auth-role": "admin", "x-auth-user-id": "1"}
    with TestClient(app) as c:
        r = c.get("/api/users", headers=headers)
    body = r.json()
    roles = sorted(row["role"] for row in body["rows"])
    assert roles == ["admin", "member", "viewer"]
