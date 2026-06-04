"""M9.1 step 1 — UserStore.list_users() lives on the Protocol and the
InMemory impl. Codex M8 finding #1: /api/users handler must not reach into
store._rows; the typed list_users() method is the contract."""

from __future__ import annotations

import inspect

from cfo_web.users import InMemoryUserStore, UserStore


def test_protocol_declares_list_users():
    assert hasattr(UserStore, "list_users"), (
        "UserStore Protocol must declare list_users"
    )
    sig = inspect.signature(UserStore.list_users)
    # Should take only self
    assert list(sig.parameters) == ["self"]


def test_inmemory_list_users_returns_ascending_by_id():
    store = InMemoryUserStore()
    a = store.insert(
        oidc_subject="sub-c", email="c@x.test", display_name="C", role="member"
    )
    b = store.insert(
        oidc_subject="sub-a", email="a@x.test", display_name="A", role="admin"
    )
    c = store.insert(
        oidc_subject="sub-b", email="b@x.test", display_name="B", role="viewer"
    )

    rows = store.list_users()
    assert [r.id for r in rows] == [a.id, b.id, c.id]
    assert [r.oidc_subject for r in rows] == ["sub-c", "sub-a", "sub-b"]


def test_inmemory_list_users_empty_when_no_users():
    assert InMemoryUserStore().list_users() == []


# --- UserStore.find_by_email_normalized (GH #30) ---


def test_protocol_declares_find_by_email_normalized():
    """Regression for #30: the filter parser called find_by_email_normalized
    on the UserStore protocol, but only Protocol-declared in filters.py and
    never required by UserStore itself. PgUserStore lacked the method, so
    every email-shaped /api/sessions?user=alice@example.com 500'd in prod."""
    assert hasattr(UserStore, "find_by_email_normalized"), (
        "UserStore Protocol must declare find_by_email_normalized — see GH #30"
    )
    sig = inspect.signature(UserStore.find_by_email_normalized)
    assert list(sig.parameters) == ["self", "email_normalized"]


def test_inmemory_find_by_email_normalized_returns_match():
    store = InMemoryUserStore()
    row = store.insert(
        account_uuid="acc_e",
        email="erin@x.test",
        email_normalized="erin@x.test",
        display_name="Erin",
        role="member",
    )
    hit = store.find_by_email_normalized("erin@x.test")
    assert hit is not None and hit.id == row.id


def test_inmemory_find_by_email_normalized_returns_none_on_miss():
    store = InMemoryUserStore()
    store.insert(
        account_uuid="acc_e",
        email="erin@x.test",
        email_normalized="erin@x.test",
        display_name="Erin",
        role="member",
    )
    assert store.find_by_email_normalized("nobody@x.test") is None
