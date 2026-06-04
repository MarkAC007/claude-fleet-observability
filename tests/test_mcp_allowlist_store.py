"""M5 step 3 — McpAllowlistStore Protocol + InMemory.

Per DESIGN §11 + §13: MCP allowlist is policy-only (not a proxy). CRUD on
`mcp_allowlist` rows; toggleable `allowed` bool. Same shape as M2's UserStore
+ M4's settings stores.
"""

import pytest

from cfo_web.mcp_allowlist_store import (
    InMemoryMcpAllowlistStore,
    McpAllowlistEntry,
)


def test_create_and_list():
    store = InMemoryMcpAllowlistStore()
    e = store.create(
        server_name="github", allowed=True, notes="approved by SRE", added_by_user_id=1
    )
    assert isinstance(e, McpAllowlistEntry)
    assert e.id > 0
    assert e.server_name == "github"
    assert e.allowed is True
    assert store.list() == [e]


def test_unique_server_name_raises():
    store = InMemoryMcpAllowlistStore()
    store.create(server_name="github", allowed=True, notes="", added_by_user_id=1)
    with pytest.raises(ValueError):
        store.create(server_name="github", allowed=False, notes="", added_by_user_id=1)


def test_set_allowed_toggles_in_place():
    store = InMemoryMcpAllowlistStore()
    e = store.create(
        server_name="weird-mcp", allowed=True, notes="", added_by_user_id=1
    )
    updated = store.set_allowed(e.id, allowed=False, actor_user_id=2)
    assert updated.id == e.id
    assert updated.allowed is False


def test_delete_removes_row():
    store = InMemoryMcpAllowlistStore()
    e = store.create(server_name="x", allowed=True, notes="", added_by_user_id=1)
    store.delete(e.id)
    assert store.list() == []
    assert store.get(e.id) is None


def test_get_returns_none_when_missing():
    store = InMemoryMcpAllowlistStore()
    assert store.get(999) is None
