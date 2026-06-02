"""M9.1 step 1 — UserStore.list_users() lives on the Protocol and the
InMemory impl. Codex M8 finding #1: /api/users handler must not reach into
store._rows; the typed list_users() method is the contract."""

from __future__ import annotations

import inspect

from cfo_web.users import InMemoryUserStore, UserStore


def test_protocol_declares_list_users():
    assert hasattr(UserStore, "list_users"), "UserStore Protocol must declare list_users"
    sig = inspect.signature(UserStore.list_users)
    # Should take only self
    assert list(sig.parameters) == ["self"]


def test_inmemory_list_users_returns_ascending_by_id():
    store = InMemoryUserStore()
    a = store.insert(oidc_subject="sub-c", email="c@x.test", display_name="C", role="member")
    b = store.insert(oidc_subject="sub-a", email="a@x.test", display_name="A", role="admin")
    c = store.insert(oidc_subject="sub-b", email="b@x.test", display_name="B", role="viewer")

    rows = store.list_users()
    assert [r.id for r in rows] == [a.id, b.id, c.id]
    assert [r.oidc_subject for r in rows] == ["sub-c", "sub-a", "sub-b"]


def test_inmemory_list_users_empty_when_no_users():
    assert InMemoryUserStore().list_users() == []
