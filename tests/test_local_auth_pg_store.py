"""M9.1 step 8 — PgLocalStore unit tests."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any


class FakeCursor:
    def __init__(self, fetchone_results=None):
        self.executed: list[tuple[str, Any]] = []
        self._fetchone = list(fetchone_results or [])

    def execute(self, sql, params=None):
        self.executed.append((sql, params))

    def fetchone(self):
        return self._fetchone.pop(0) if self._fetchone else None

    def fetchall(self):
        return []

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


def test_pg_local_store_exists():
    from cfo_web.local_auth import PgLocalStore  # noqa: F401


def test_find_by_email_normalized_uses_indexed_column():
    from cfo_web.local_auth import PgLocalStore

    cur = FakeCursor(fetchone_results=[(1, "Admin@x", "admin@x", "h$$h", 7)])
    store = PgLocalStore(factory_for(cur))
    a = store.find_by_email_normalized("admin@x")
    assert a is not None and a.id == 1 and a.user_id == 7 and a.email == "Admin@x"
    sql, params = cur.executed[0]
    assert "WHERE email_normalized = %s" in sql
    assert params == ("admin@x",)


def test_find_returns_none_when_no_hit():
    from cfo_web.local_auth import PgLocalStore

    cur = FakeCursor(fetchone_results=[None])
    store = PgLocalStore(factory_for(cur))
    assert store.find_by_email_normalized("nobody@x") is None


def test_insert_emits_insert_with_bcrypt_hash_intact():
    from cfo_web.local_auth import PgLocalStore

    cur = FakeCursor(fetchone_results=[(42,)])
    conn = FakeConn(cur)
    store = PgLocalStore(factory_for(cur, conn))
    bcrypt_hash = "$2b$12$" + "x" * 53
    row = store.insert(
        email="Bob@x",
        email_normalized="bob@x",
        password_hash=bcrypt_hash,
        user_id=7,
    )
    assert row.id == 42 and row.password_hash == bcrypt_hash
    sql, params = cur.executed[0]
    assert "INSERT INTO local_accounts" in sql
    assert "RETURNING id" in sql
    assert bcrypt_hash in params  # the hash is stored verbatim, not re-hashed
    assert conn.committed


def test_count_returns_int():
    from cfo_web.local_auth import PgLocalStore

    cur = FakeCursor(fetchone_results=[(3,)])
    store = PgLocalStore(factory_for(cur))
    assert store.count() == 3
    sql, _ = cur.executed[0]
    assert "SELECT COUNT(*)" in sql.upper()
    assert "FROM local_accounts" in sql
