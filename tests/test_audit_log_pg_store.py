"""M8 step 2 — PgAuditLogStore (psycopg-backed) — unit test via a stub
connect_factory that captures the SQL + params for each call. Same shape
as M7's PostgresBrandStore (memory:pattern) but with a richer query
surface, so we lock the INSERT and SELECT shapes here.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

import pytest

from cfo_web.audit_log import AuditLogRow, PgAuditLogStore


class FakeCursor:
    def __init__(self, fetchone_results=None, fetchall_results=None):
        self.executed: list[tuple[str, Any]] = []
        self._fetchone = list(fetchone_results or [])
        self._fetchall = list(fetchall_results or [])
        self.description = None

    def execute(self, sql, params=None):
        self.executed.append((sql, params))

    def fetchone(self):
        if not self._fetchone:
            return None
        return self._fetchone.pop(0)

    def fetchall(self):
        if not self._fetchall:
            return []
        return self._fetchall.pop(0)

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


def test_append_inserts_with_returning_id_and_at():
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    cur = FakeCursor(fetchone_results=[(42, now)])
    store = PgAuditLogStore(make_factory(cur))

    row = store.append(
        actor_user_id=7,
        action="brand.update",
        target_type="brand",
        target_id="1",
        before_json={"org_name": "Old"},
        after_json={"org_name": "New"},
    )

    assert row.id == 42
    assert row.at == now
    assert row.actor_user_id == 7
    assert row.action == "brand.update"

    # One INSERT, returns id + at. The `at` column MUST NOT appear in the
    # column list — Postgres DEFAULT now() is the canonical writer.
    assert len(cur.executed) == 1
    sql, params = cur.executed[0]
    upper = sql.upper().replace("\n", " ")
    assert "INSERT INTO AUDIT_LOG" in upper
    assert "RETURNING ID, AT" in upper
    # `at` may appear in RETURNING but must NOT appear in the column list.
    col_list_start = sql.upper().find("(")
    col_list_end = sql.upper().find(")")
    column_list = sql[col_list_start : col_list_end + 1].lower()
    assert "at" not in column_list.replace(
        "actor_user_id", ""
    )  # 'at' is a substring of actor; sanitize
    # Positional binds, not %(name)s style.
    assert "%s" in sql
    # The five mutating columns are in the bind tuple.
    assert params == (
        7,
        "brand.update",
        "brand",
        "1",
        '{"org_name": "Old"}',
        '{"org_name": "New"}',
    )


def test_append_with_null_targets():
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    cur = FakeCursor(fetchone_results=[(1, now)])
    store = PgAuditLogStore(make_factory(cur))
    row = store.append(actor_user_id=None, action="local_action")
    assert row.target_type is None
    assert row.target_id is None
    assert row.before_json is None
    assert row.after_json is None
    sql, params = cur.executed[0]
    assert params == (None, "local_action", None, None, None, None)


def test_query_no_filters_emits_at_desc_with_limit_offset():
    cur = FakeCursor(fetchall_results=[[]])
    store = PgAuditLogStore(make_factory(cur))
    store.query(limit=50, offset=10)
    sql, params = cur.executed[0]
    upper = sql.upper()
    assert "SELECT" in upper
    assert "FROM AUDIT_LOG" in upper
    assert "ORDER BY AT DESC" in upper
    assert "LIMIT" in upper and "OFFSET" in upper
    # No WHERE clause when no filters.
    assert "WHERE" not in upper
    assert 50 in params and 10 in params


def test_query_combines_filters_into_where_with_positional_binds():
    cur = FakeCursor(fetchall_results=[[]])
    store = PgAuditLogStore(make_factory(cur))
    since = datetime(2026, 6, 1, tzinfo=timezone.utc)
    until = datetime(2026, 6, 2, tzinfo=timezone.utc)
    store.query(
        actor_user_id=1,
        action="brand.update",
        action_prefix=None,
        target_type="brand",
        target_id="1",
        since=since,
        until=until,
        limit=10,
        offset=0,
    )
    sql, params = cur.executed[0]
    upper = sql.upper()
    assert "WHERE" in upper
    assert "ACTOR_USER_ID = %S" in upper
    assert "ACTION = %S" in upper
    assert "TARGET_TYPE = %S" in upper
    assert "TARGET_ID = %S" in upper
    assert "AT >= %S" in upper
    assert "AT <= %S" in upper
    # All filter values + limit + offset present in params.
    assert 1 in params and "brand.update" in params and "brand" in params
    assert "1" in params and since in params and until in params
    assert 10 in params and 0 in params


def test_query_action_prefix_uses_like():
    cur = FakeCursor(fetchall_results=[[]])
    store = PgAuditLogStore(make_factory(cur))
    store.query(action_prefix="mcp_allowlist.", limit=10, offset=0)
    sql, params = cur.executed[0]
    assert "LIKE %s" in sql.lower() or "LIKE %S" in sql.upper()
    assert "mcp_allowlist.%" in params


def test_count_emits_count_star_with_same_filters():
    cur = FakeCursor(fetchone_results=[(7,)])
    store = PgAuditLogStore(make_factory(cur))
    n = store.count(actor_user_id=1, action_prefix="mcp.")
    assert n == 7
    sql, params = cur.executed[0]
    upper = sql.upper()
    assert "SELECT COUNT(*)" in upper
    assert "FROM AUDIT_LOG" in upper
    assert "WHERE" in upper
    assert 1 in params
    assert "mcp.%" in params


def test_query_rows_round_trip_from_fetchall():
    now = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    cur = FakeCursor(
        fetchall_results=[
            [
                (
                    1,
                    7,
                    "brand.update",
                    "brand",
                    "1",
                    {"org_name": "Old"},
                    {"org_name": "New"},
                    now,
                ),
            ]
        ]
    )
    store = PgAuditLogStore(make_factory(cur))
    rows = store.query(limit=10)
    assert len(rows) == 1
    r = rows[0]
    assert isinstance(r, AuditLogRow)
    assert r.id == 1
    assert r.actor_user_id == 7
    assert r.action == "brand.update"
    assert r.before_json == {"org_name": "Old"}
    assert r.after_json == {"org_name": "New"}
    assert r.at == now


def test_query_rejects_negative_limit_or_offset():
    cur = FakeCursor()
    store = PgAuditLogStore(make_factory(cur))
    with pytest.raises(ValueError):
        store.query(limit=-1)
    with pytest.raises(ValueError):
        store.query(offset=-1)
    assert cur.executed == []
