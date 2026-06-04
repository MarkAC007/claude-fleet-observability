"""M9.1 step 9 — PgTelemetrySettingsStore unit tests."""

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


def test_pg_telemetry_settings_class_exists():
    from cfo_web.settings_store import PgTelemetrySettingsStore  # noqa: F401


def test_get_returns_existing_row_or_defaults():
    from cfo_web.settings_store import PgTelemetrySettingsStore, TelemetrySettings

    cur = FakeCursor(
        fetchone_results=[
            (True, False, True, "https://otlp", "grpc", "x:1"),
        ]
    )
    store = PgTelemetrySettingsStore(factory_for(cur))
    s = store.get()
    assert isinstance(s, TelemetrySettings)
    assert s.log_user_prompts is True
    assert s.otlp_protocol == "grpc"
    sql, _ = cur.executed[0]
    assert "FROM telemetry_settings" in sql
    assert "WHERE id = 1" in sql


def test_get_seeds_defaults_when_empty():
    from cfo_web.settings_store import (
        DEFAULT_OTLP_ENDPOINT,
        DEFAULT_OTLP_PROTOCOL,
        PgTelemetrySettingsStore,
    )

    cur = FakeCursor(
        fetchone_results=[
            None,
            (False, False, False, DEFAULT_OTLP_ENDPOINT, DEFAULT_OTLP_PROTOCOL, ""),
        ]
    )
    conn = FakeConn(cur)
    store = PgTelemetrySettingsStore(factory_for(cur, conn))
    s = store.get()
    assert s.log_user_prompts is False
    assert s.otlp_endpoint == DEFAULT_OTLP_ENDPOINT
    insert_sql = next(
        s for s, _ in cur.executed if "INSERT INTO telemetry_settings" in s
    )
    assert "ON CONFLICT (id) DO NOTHING" in insert_sql
    assert conn.committed


def test_update_emits_upsert_with_actor_and_commits():
    from cfo_web.settings_store import PgTelemetrySettingsStore, TelemetrySettings

    cur = FakeCursor(fetchone_results=[(True, True, True, "x", "grpc", "k:v")])
    conn = FakeConn(cur)
    store = PgTelemetrySettingsStore(factory_for(cur, conn))
    new = TelemetrySettings(
        log_user_prompts=True,
        log_tool_details=True,
        log_tool_content=True,
        otlp_endpoint="x",
        otlp_protocol="grpc",
        otlp_headers="k:v",
    )
    s = store.update(new, actor_user_id=3)
    assert s.log_user_prompts is True
    update_sql = next(
        (
            s_
            for s_, _ in cur.executed
            if "INSERT INTO telemetry_settings" in s_
            or "UPDATE telemetry_settings" in s_
        ),
        None,
    )
    assert update_sql is not None
    assert "ON CONFLICT (id)" in update_sql
    assert "updated_by_user_id" in update_sql
    assert conn.committed


# ---------- PgRedactionRulesStore --------------------------------------------


def test_pg_redaction_rules_class_exists():
    from cfo_web.settings_store import PgRedactionRulesStore  # noqa: F401


def test_create_enforces_closed_set_surface():
    import pytest
    from cfo_web.settings_store import PgRedactionRulesStore

    cur = FakeCursor()
    store = PgRedactionRulesStore(factory_for(cur))
    with pytest.raises(ValueError, match="unknown surface"):
        store.create(
            surface="evil",
            action="drop",
            target_attr="x",
            pattern=None,
            created_by_user_id=None,
        )
    # SQL never executed because validation fired first.
    assert cur.executed == []


def test_create_enforces_closed_set_action():
    import pytest
    from cfo_web.settings_store import PgRedactionRulesStore

    cur = FakeCursor()
    store = PgRedactionRulesStore(factory_for(cur))
    with pytest.raises(ValueError, match="unknown action"):
        store.create(
            surface="cowork",
            action="evil",
            target_attr="x",
            pattern=None,
            created_by_user_id=None,
        )


def test_create_inserts_and_returns_active_row():
    from cfo_web.settings_store import PgRedactionRulesStore

    cur = FakeCursor(fetchone_results=[(7,)])
    conn = FakeConn(cur)
    store = PgRedactionRulesStore(factory_for(cur, conn))
    rule = store.create(
        surface="cowork",
        action="drop",
        target_attr="user.email",
        pattern=None,
        created_by_user_id=4,
    )
    assert rule.id == 7 and rule.active is True
    assert rule.surface == "cowork" and rule.action == "drop"
    sql, params = cur.executed[0]
    assert "INSERT INTO redaction_rules" in sql
    assert "RETURNING id" in sql
    assert "cowork" in params and "drop" in params
    assert conn.committed
