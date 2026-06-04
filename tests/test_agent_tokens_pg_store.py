"""M9.1 step 6 — PgAgentTokenStore (claim codes + tokens) unit tests."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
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
# FUTURE/PAST relative to real now() — the impl uses datetime.now(timezone.utc)
# to validate expiry, so the test fixture must match.
_REAL_NOW = datetime.now(timezone.utc)
FUTURE = _REAL_NOW + timedelta(minutes=10)


def test_pg_agent_token_class_exists():
    from cfo_web.agent_tokens import PgAgentTokenStore  # noqa: F401


def test_issue_claim_code_inserts_hash_and_returns_plaintext():
    from cfo_web.agent_tokens import PgAgentTokenStore, _sha

    cur = FakeCursor(fetchone_results=[(1, NOW, FUTURE)])
    conn = FakeConn(cur)
    store = PgAgentTokenStore(factory_for(cur, conn))
    code = store.issue_claim_code(user_id=7, ttl_seconds=600)
    # plaintext is what the dashboard shows the user
    assert isinstance(code, str) and len(code) == 8
    sql, params = cur.executed[0]
    assert "INSERT INTO cc_agent_claim_codes" in sql
    # Anti: only the hash goes into the DB, never the plaintext.
    assert _sha(code) in params
    assert code not in params
    assert conn.committed


def test_consume_claim_code_mints_token_and_marks_claimed():
    from cfo_web.agent_tokens import PgAgentTokenStore, _sha

    code = "ABCD2345"
    cur = FakeCursor(
        fetchone_results=[
            # SELECT id, user_id, expires_at, claimed_at FROM claim WHERE code_hash
            (5, 7, FUTURE, None),
            # INSERT INTO cc_agent_tokens RETURNING id, issued_at
            (12, NOW),
        ]
    )
    conn = FakeConn(cur)
    store = PgAgentTokenStore(factory_for(cur, conn))
    user_id, token_plaintext = store.consume_claim_code(
        code=code,
        machine_id="host-A",
        machine_name="laptop",
    )
    assert user_id == 7
    assert isinstance(token_plaintext, str)
    # 3 executes: select-claim, insert-token, update-claim-claimed
    select_sql, _ = cur.executed[0]
    insert_sql, insert_params = cur.executed[1]
    update_sql, _ = cur.executed[2]
    assert "SELECT" in select_sql and "cc_agent_claim_codes" in select_sql
    assert "INSERT INTO cc_agent_tokens" in insert_sql
    # Token plaintext does NOT appear in any params; only the hash does.
    for _sql, params in cur.executed:
        assert token_plaintext not in (params or ())
    assert _sha(token_plaintext) in insert_params
    assert "UPDATE cc_agent_claim_codes" in update_sql
    assert "claimed_at = now()" in update_sql
    assert conn.committed


def test_consume_raises_when_code_unknown():
    import pytest
    from cfo_web.agent_tokens import AgentTokenError, PgAgentTokenStore

    cur = FakeCursor(fetchone_results=[None])
    store = PgAgentTokenStore(factory_for(cur))
    with pytest.raises(AgentTokenError, match="unknown or invalid"):
        store.consume_claim_code(code="ZZZZ2222", machine_id="x", machine_name=None)


def test_consume_raises_when_expired():
    import pytest
    from cfo_web.agent_tokens import AgentTokenError, PgAgentTokenStore

    past = _REAL_NOW - timedelta(minutes=1)
    cur = FakeCursor(fetchone_results=[(1, 7, past, None)])
    store = PgAgentTokenStore(factory_for(cur))
    with pytest.raises(AgentTokenError, match="expired"):
        store.consume_claim_code(code="ABCD2345", machine_id="x", machine_name=None)


def test_consume_raises_when_already_claimed():
    import pytest
    from cfo_web.agent_tokens import AgentTokenError, PgAgentTokenStore

    cur = FakeCursor(fetchone_results=[(1, 7, FUTURE, NOW)])
    store = PgAgentTokenStore(factory_for(cur))
    with pytest.raises(AgentTokenError, match="already consumed"):
        store.consume_claim_code(code="ABCD2345", machine_id="x", machine_name=None)


def test_lookup_token_returns_row_for_hash():
    from cfo_web.agent_tokens import PgAgentTokenStore

    cur = FakeCursor(
        fetchone_results=[
            (12, 7, "hashvalue", "host-A", "laptop", NOW, None, None),
        ]
    )
    store = PgAgentTokenStore(factory_for(cur))
    row = store.lookup_token("plaintext-token")
    assert row is not None and row.id == 12 and row.user_id == 7
    sql, params = cur.executed[0]
    assert "WHERE token_hash = %s" in sql


def test_list_for_user_orders_by_id():
    from cfo_web.agent_tokens import PgAgentTokenStore

    cur = FakeCursor(
        fetchall_results=[
            [
                (1, 7, "h1", "host-A", "a", NOW, None, None),
                (2, 7, "h2", "host-B", "b", NOW, None, None),
            ]
        ]
    )
    store = PgAgentTokenStore(factory_for(cur))
    rows = store.list_for_user(user_id=7)
    assert [r.id for r in rows] == [1, 2]
    sql, params = cur.executed[0]
    assert "WHERE user_id = %s" in sql
    assert "ORDER BY id" in sql


def test_revoke_updates_revoked_at_not_delete():
    from cfo_web.agent_tokens import PgAgentTokenStore

    cur = FakeCursor()
    conn = FakeConn(cur)
    store = PgAgentTokenStore(factory_for(cur, conn))
    store.revoke(12, actor_user_id=2)
    sql, params = cur.executed[0]
    # Soft-revoke = UPDATE, never DELETE FROM cc_agent_tokens.
    assert "UPDATE cc_agent_tokens" in sql
    assert "revoked_at = now()" in sql
    assert "DELETE" not in sql
    assert conn.committed


def test_mark_seen_updates_last_seen_at():
    from cfo_web.agent_tokens import PgAgentTokenStore

    cur = FakeCursor()
    conn = FakeConn(cur)
    store = PgAgentTokenStore(factory_for(cur, conn))
    store.mark_seen(12)
    sql, params = cur.executed[0]
    assert "UPDATE cc_agent_tokens" in sql
    assert "last_seen_at = now()" in sql
    assert params == (12,)
    assert conn.committed
