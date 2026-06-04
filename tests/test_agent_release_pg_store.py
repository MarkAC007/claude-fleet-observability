"""M9.1 step 7 — PgAgentReleaseStore unit tests."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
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


NOW = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)


def test_pg_agent_release_class_exists():
    from cfo_web.agent_release_store import PgAgentReleaseStore  # noqa: F401


def test_get_seeds_row_on_first_read():
    """First read against an empty table inserts (1, 'stable', NULL, NULL,
    NULL, now()) so the API never returns 404."""
    from cfo_web.agent_release_store import PgAgentReleaseStore

    cur = FakeCursor(
        fetchone_results=[
            None,  # initial select: empty
            ("stable", None, None, None, NOW),  # post-seed select
        ]
    )
    conn = FakeConn(cur)
    store = PgAgentReleaseStore(factory_for(cur, conn))
    cfg = store.get()
    assert cfg.channel == "stable"
    assert cfg.current_version is None
    sqls = [s for s, _ in cur.executed]
    assert any("SELECT" in s and "agent_release_config" in s for s in sqls)
    assert any("INSERT INTO agent_release_config" in s for s in sqls)
    assert conn.committed


def test_get_returns_existing_row_no_seed():
    from cfo_web.agent_release_store import PgAgentReleaseStore

    cur = FakeCursor(fetchone_results=[("beta", "1.2.3", "1.0.0", None, NOW)])
    store = PgAgentReleaseStore(factory_for(cur))
    cfg = store.get()
    assert cfg.channel == "beta"
    assert cfg.current_version == "1.2.3"
    # Exactly one SELECT, no INSERT.
    assert len(cur.executed) == 1
    assert "INSERT" not in cur.executed[0][0]


def test_update_uses_on_conflict_update_and_commits():
    from cfo_web.agent_release_store import PgAgentReleaseStore

    cur = FakeCursor(
        fetchone_results=[
            ("beta", "1.3.0", "1.0.0", None, NOW),  # post-update select
        ]
    )
    conn = FakeConn(cur)
    store = PgAgentReleaseStore(factory_for(cur, conn))
    cfg = store.update(actor_user_id=2, current_version="1.3.0", channel="beta")
    assert cfg.current_version == "1.3.0" and cfg.channel == "beta"
    update_sql = next(
        (
            s
            for s, _ in cur.executed
            if "INSERT INTO agent_release_config" in s
            or "UPDATE agent_release_config" in s
        ),
        None,
    )
    assert update_sql is not None
    # Use ON CONFLICT (id) DO UPDATE so the singleton row contract holds.
    assert "ON CONFLICT (id)" in update_sql
    assert conn.committed


def test_update_rejects_unknown_fields():
    import pytest
    from cfo_web.agent_release_store import PgAgentReleaseStore

    cur = FakeCursor()
    store = PgAgentReleaseStore(factory_for(cur))
    with pytest.raises(TypeError, match="unknown release-config"):
        store.update(actor_user_id=None, evil="payload")
