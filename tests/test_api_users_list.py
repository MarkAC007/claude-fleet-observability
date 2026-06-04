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


def test_list_uses_typed_method_not_rows_attr():
    """M9.1 step 2 — handler must call store.list_users() and never reach
    into store._rows. Replaces the M8 escape-hatch flagged by codex review."""
    from unittest.mock import MagicMock

    from cfo_web.users import UserRow

    canned = [
        UserRow(
            id=1, oidc_subject="admin", email="a@x", display_name="Admin", role="admin"
        ),
        UserRow(
            id=2, oidc_subject="bob", email="b@x", display_name="Bob", role="member"
        ),
    ]
    fake = MagicMock()
    fake.list_users.return_value = canned
    # Anti-rows: any test access to ._rows raises explicitly.
    type(fake)._rows = property(
        lambda self: (_ for _ in ()).throw(
            AttributeError("handler must not touch _rows")
        )
    )

    users_mod.set_user_store(fake)
    try:
        headers = {"x-auth-role": "admin", "x-auth-user-id": "1"}
        with TestClient(app) as c:
            r = c.get("/api/users", headers=headers)
    finally:
        users_mod.set_user_store(InMemoryUserStore())

    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 2
    assert [row["id"] for row in body["rows"]] == [1, 2]
    fake.list_users.assert_called_once_with()
