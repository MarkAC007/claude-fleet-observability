"""M9.1 step 5 — PgMcpAllowlistStore unit tests against FakeCursor."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any


class FakeCursor:
    def __init__(self, fetchone_results=None, fetchall_results=None):
        self.executed: list[tuple[str, Any]] = []
        self._fetchone = list(fetchone_results or [])
        self._fetchall = list(fetchall_results or [])

    def execute(self, sql, params=None):
        self.executed.append((sql, params))

    def fetchone(self):
        return self._fetchone.pop(0) if self._fetchone else None

    def fetchall(self):
        return self._fetchall.pop(0) if self._fetchall else []

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


class FakeConn:
    def __init__(self, cur):
        self._cur = cur
        self.committed = False

    def cursor(self):
        return self._cur

    def commit(self):
        self.committed = True

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def factory_for(cur, conn=None):
    c = conn or FakeConn(cur)

    @contextmanager
    def factory():
        yield c

    return factory


NOW = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)


def test_pg_mcp_class_exists():
    from cfo_web.mcp_allowlist_store import PgMcpAllowlistStore  # noqa: F401


def test_create_inserts_and_returns_entry():
    from cfo_web.mcp_allowlist_store import PgMcpAllowlistStore

    cur = FakeCursor(fetchone_results=[(1, NOW)])
    conn = FakeConn(cur)
    store = PgMcpAllowlistStore(factory_for(cur, conn))
    entry = store.create(
        server_name="github",
        allowed=True,
        notes="repo CRUD",
        added_by_user_id=2,
    )
    assert entry.id == 1 and entry.server_name == "github" and entry.allowed is True
    sql, params = cur.executed[0]
    assert "INSERT INTO mcp_allowlist" in sql
    assert "RETURNING id, added_at" in sql
    assert conn.committed


def test_get_selects_by_id():
    from cfo_web.mcp_allowlist_store import PgMcpAllowlistStore

    cur = FakeCursor(fetchone_results=[(3, "github", True, NOW, 2, "")])
    store = PgMcpAllowlistStore(factory_for(cur))
    e = store.get(3)
    assert e is not None and e.id == 3 and e.server_name == "github"
    sql, params = cur.executed[0]
    assert "WHERE id = %s" in sql
    assert params == (3,)


def test_list_orders_by_server_name():
    from cfo_web.mcp_allowlist_store import PgMcpAllowlistStore

    cur = FakeCursor(
        fetchall_results=[
            [
                (1, "alpha", True, NOW, None, ""),
                (2, "beta", False, NOW, None, ""),
            ]
        ]
    )
    store = PgMcpAllowlistStore(factory_for(cur))
    rows = store.list()
    assert [r.server_name for r in rows] == ["alpha", "beta"]
    sql, _ = cur.executed[0]
    assert "ORDER BY server_name" in sql


def test_set_allowed_updates_and_commits():
    from cfo_web.mcp_allowlist_store import PgMcpAllowlistStore

    cur = FakeCursor(fetchone_results=[(1, "github", False, NOW, 2, "")])
    conn = FakeConn(cur)
    store = PgMcpAllowlistStore(factory_for(cur, conn))
    store.set_allowed(1, allowed=False, actor_user_id=2)
    sql, params = cur.executed[0]
    assert "UPDATE mcp_allowlist" in sql
    assert "SET allowed = %s" in sql
    assert params[0] is False
    assert conn.committed


def test_delete_emits_delete_and_commits():
    from cfo_web.mcp_allowlist_store import PgMcpAllowlistStore

    cur = FakeCursor()
    conn = FakeConn(cur)
    store = PgMcpAllowlistStore(factory_for(cur, conn))
    store.delete(7)
    sql, params = cur.executed[0]
    assert "DELETE FROM mcp_allowlist" in sql
    assert "WHERE id = %s" in sql
    assert params == (7,)
    assert conn.committed
