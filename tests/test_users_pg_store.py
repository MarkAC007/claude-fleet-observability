"""M9.1 step 3 — PgUserStore (psycopg-backed) unit tests.

Same FakeCursor/make_factory shape as tests/test_audit_log_pg_store.py.
Locks the INSERT/SELECT/UPDATE shapes that the live Postgres impl emits.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any


class FakeCursor:
    def __init__(self, fetchone_results=None):
        self.executed: list[tuple[str, Any]] = []
        self._fetchone = list(fetchone_results or [])
        self.description = None

    def execute(self, sql, params=None):
        self.executed.append((sql, params))

    def fetchone(self):
        if not self._fetchone:
            return None
        return self._fetchone.pop(0)

    def fetchall(self):
        return []

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


class FakeConn:
    def __init__(self, cursor: FakeCursor):
        self._cur = cursor
        self.committed = False

    def cursor(self):
        return self._cur

    def commit(self):
        self.committed = True

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def make_factory(cursor: FakeCursor):
    @contextmanager
    def factory():
        yield FakeConn(cursor)

    return factory


def test_pguserstore_exists():
    from cfo_web.users import PgUserStore  # noqa: F401


def test_insert_returns_row_with_returned_id_and_commits():
    from cfo_web.users import PgUserStore

    cur = FakeCursor(fetchone_results=[(42,)])
    conn = FakeConn(cur)

    @contextmanager
    def factory():
        yield conn

    store = PgUserStore(factory)
    row = store.insert(
        oidc_subject="sub-X",
        account_uuid="acc_1",
        enduser_id=None,
        email="x@y.test",
        email_normalized="x@y.test",
        display_name="X",
        role="admin",
    )
    assert row.id == 42
    assert row.oidc_subject == "sub-X"
    assert row.role == "admin"
    sql, params = cur.executed[0]
    assert sql.lstrip().upper().startswith("INSERT INTO USERS")
    assert "RETURNING id" in sql
    assert conn.committed is True


def test_find_by_subject_returns_row_or_none():
    from cfo_web.users import PgUserStore

    cur = FakeCursor(
        fetchone_results=[
            # SELECT projection columns: id, oidc_subject, account_uuid,
            # enduser_id, email, email_normalized, display_name, role, team.
            (7, "sub-A", "acc_1", None, "a@x", "a@x", "Alice", "admin", None),
            None,
        ]
    )
    store = PgUserStore(make_factory(cur))

    hit = store.find_by_subject("sub-A")
    assert hit is not None
    assert hit.id == 7 and hit.role == "admin"
    assert hit.team is None

    miss = store.find_by_subject("nope")
    assert miss is None


def test_find_by_account_uuid_uses_account_uuid_column():
    from cfo_web.users import PgUserStore

    cur = FakeCursor(fetchone_results=[None])
    store = PgUserStore(make_factory(cur))
    store.find_by_account_uuid("acc_X")
    sql, params = cur.executed[0]
    assert "account_uuid" in sql
    assert params == ("acc_X",)


def test_find_by_enduser_id_uses_enduser_id_column():
    from cfo_web.users import PgUserStore

    cur = FakeCursor(fetchone_results=[None])
    store = PgUserStore(make_factory(cur))
    store.find_by_enduser_id("eu_X")
    sql, params = cur.executed[0]
    assert "enduser_id" in sql
    assert params == ("eu_X",)


def test_get_uses_id_column():
    from cfo_web.users import PgUserStore

    cur = FakeCursor(fetchone_results=[None])
    store = PgUserStore(make_factory(cur))
    store.get(99)
    sql, params = cur.executed[0]
    assert "id = %s" in sql
    assert params == (99,)


def test_update_role_emits_update_and_commits():
    from cfo_web.users import PgUserStore

    cur = FakeCursor()
    conn = FakeConn(cur)

    @contextmanager
    def factory():
        yield conn

    store = PgUserStore(factory)
    store.update_role(7, "viewer")
    sql, params = cur.executed[0]
    assert sql.lstrip().upper().startswith("UPDATE USERS")
    assert "SET role = %s" in sql
    assert params == ("viewer", 7)
    assert conn.committed is True


def test_update_last_seen_emits_update_now_and_commits():
    from cfo_web.users import PgUserStore

    cur = FakeCursor()
    conn = FakeConn(cur)

    @contextmanager
    def factory():
        yield conn

    store = PgUserStore(factory)
    store.update_last_seen(7)
    sql, params = cur.executed[0]
    assert sql.lstrip().upper().startswith("UPDATE USERS")
    assert "last_seen_at = now()" in sql
    assert params == (7,)
    assert conn.committed is True


def test_list_users_orders_by_id_asc_with_cap():
    from cfo_web.users import PgUserStore

    cur = FakeCursor()
    # Stub fetchall to return three rows.
    cur._fetchall_rows = [
        [
            # 9-column projection: …, role, team
            (1, "s1", None, "eu1", "a@x", "a@x", "A", "admin", "engineering"),
            (2, "s2", "acc_2", None, "b@x", "b@x", "B", "member", None),
            (3, "s3", None, "eu3", "c@x", "c@x", "C", "viewer", "platform"),
        ]
    ]
    cur.fetchall = lambda: cur._fetchall_rows.pop(0) if cur._fetchall_rows else []

    store = PgUserStore(make_factory(cur))
    rows = store.list_users()
    sql, _ = cur.executed[0]
    assert "ORDER BY id" in sql
    assert "LIMIT" in sql.upper()
    assert [r.id for r in rows] == [1, 2, 3]
    assert rows[1].role == "member"


def test_no_fstring_user_input_in_sql():
    """Anti: every SQL string in PgUserStore is a literal — no f-string
    interpolation that pulls user input into a SQL identifier."""
    import ast
    import pathlib

    src = pathlib.Path("web/cfo_web/users.py").read_text()
    tree = ast.parse(src)
    pg_class = next(
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.ClassDef) and n.name == "PgUserStore"
    )
    for node in ast.walk(pg_class):
        if isinstance(node, ast.Call):
            func = node.func
            attr_name = getattr(func, "attr", None)
            if attr_name == "execute":
                # First positional arg is the SQL string.
                if node.args:
                    first = node.args[0]
                    if isinstance(first, ast.JoinedStr):
                        # f-string used for SQL — only allowed if it
                        # interpolates only literal strings (no Names).
                        for v in first.values:
                            if isinstance(v, ast.FormattedValue):
                                # Must wrap a constant expression.
                                if not isinstance(v.value, ast.Constant):
                                    raise AssertionError(
                                        "PgUserStore.execute() got f-string "
                                        "with non-constant interpolation"
                                    )
