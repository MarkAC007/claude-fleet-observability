"""M9.1 step 4 — PgSkillsRegistryStore + PgSkillOptinsStore unit tests.

Locks the SQL shape emitted by every method against a FakeCursor.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any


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


def factory_for(cur: FakeCursor, conn: FakeConn | None = None):
    c = conn or FakeConn(cur)

    @contextmanager
    def factory():
        yield c

    return factory


NOW = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
SKILL_ROW = (
    1,
    "git-checkpoint",
    "1.0.0",
    "draft",
    "uploaded",
    "mandatory",
    7,
    "checkpoint helper",
    {"files": []},
    None,
    NOW,
    None,
    None,
    None,
    None,
    None,
    None,
    None,
    None,
)


def test_pg_skills_classes_exist():
    from cfo_web.skills_store import PgSkillOptinsStore, PgSkillsRegistryStore  # noqa: F401


def test_create_draft_inserts_and_returns_skill():
    from cfo_web.skills_store import PgSkillsRegistryStore

    cur = FakeCursor(fetchone_results=[(SKILL_ROW[0], NOW)])
    conn = FakeConn(cur)
    store = PgSkillsRegistryStore(factory_for(cur, conn))
    s = store.create_draft(
        name="git-checkpoint",
        version="1.0.0",
        requirement="mandatory",
        owner_user_id=7,
        description="checkpoint helper",
        manifest_json={"files": []},
    )
    assert s.id == 1 and s.status == "draft" and s.requirement == "mandatory"
    sql, _params = cur.executed[0]
    assert "INSERT INTO skills_registry" in sql
    assert "RETURNING id, created_at" in sql
    assert conn.committed


def test_upsert_bundled_uses_on_conflict_and_preserves_lifecycle():
    from cfo_web.skills_store import PgSkillsRegistryStore

    cur = FakeCursor(fetchone_results=[SKILL_ROW])
    store = PgSkillsRegistryStore(factory_for(cur))
    store.upsert_bundled(
        name="git-checkpoint",
        version="1.0.0",
        requirement="mandatory",
        description="updated",
        manifest_json={"files": ["x"]},
    )
    sql, _params = cur.executed[0]
    # Bundled inserts must use ON CONFLICT (name, version) so re-seeds don't
    # overwrite lifecycle (approved_at, deprecated_at). Idempotency Anti.
    assert "ON CONFLICT (name, version)" in sql
    assert "DO UPDATE" in sql
    # Lifecycle columns MUST NOT appear in the SET clause (between DO UPDATE
    # and RETURNING). The RETURNING column list naturally mentions them — that's
    # fine; we only care about what the re-seed mutates.
    after_do_update = sql.split("DO UPDATE")[1]
    set_block = after_do_update.split("RETURNING")[0]
    for forbidden in (
        "approved_at",
        "deprecated_at",
        "approved_by_user_id",
        "rejected_at",
    ):
        assert forbidden not in set_block, f"{forbidden} leaked into bundled re-seed"


def test_get_by_name_version_selects_with_unique_keys():
    from cfo_web.skills_store import PgSkillsRegistryStore

    cur = FakeCursor(fetchone_results=[None])
    store = PgSkillsRegistryStore(factory_for(cur))
    store.get_by_name_version("git-checkpoint", "1.0.0")
    sql, params = cur.executed[0]
    assert "WHERE name = %s AND version = %s" in sql
    assert params == ("git-checkpoint", "1.0.0")


def test_list_filters_status_and_requirement():
    from cfo_web.skills_store import PgSkillsRegistryStore

    cur = FakeCursor(fetchall_results=[[]])
    store = PgSkillsRegistryStore(factory_for(cur))
    store.list(status="approved", requirement="recommended")
    sql, params = cur.executed[0]
    assert "status = %s" in sql
    assert "requirement = %s" in sql
    assert "ORDER BY name" in sql
    assert "approved" in params and "recommended" in params


def test_latest_approved_orders_by_version_desc():
    from cfo_web.skills_store import PgSkillsRegistryStore

    cur = FakeCursor(fetchall_results=[[]])
    store = PgSkillsRegistryStore(factory_for(cur))
    store.latest_approved("git-checkpoint")
    sql, params = cur.executed[0]
    assert "status = 'approved'" in sql or ("status = %s" in sql)
    assert "ORDER BY" in sql
    assert "LIMIT 1" in sql.upper()


def test_submit_legal_transition_updates_status_to_review():
    from cfo_web.skills_store import PgSkillsRegistryStore

    # First fetchone: current status (draft). Second: refreshed row.
    cur = FakeCursor(fetchone_results=[("draft",), SKILL_ROW])
    conn = FakeConn(cur)
    store = PgSkillsRegistryStore(factory_for(cur, conn))
    store.submit(1, actor_user_id=2)
    # First exec selects status; second exec updates.
    update_sql = next(s for s, _ in cur.executed if "UPDATE skills_registry" in s)
    assert "status = 'review'" in update_sql or "status = %s" in update_sql
    assert "submitted_at = now()" in update_sql
    assert conn.committed


def test_submit_illegal_transition_raises():
    import pytest
    from cfo_web.skills_store import PgSkillsRegistryStore

    cur = FakeCursor(fetchone_results=[("approved",)])
    store = PgSkillsRegistryStore(factory_for(cur))
    with pytest.raises(ValueError, match="illegal transition"):
        store.submit(1, actor_user_id=2)


def test_approve_records_approver_and_timestamp():
    from cfo_web.skills_store import PgSkillsRegistryStore

    cur = FakeCursor(fetchone_results=[("review",), SKILL_ROW])
    store = PgSkillsRegistryStore(factory_for(cur))
    store.approve(1, actor_user_id=3)
    update_sql = next(s for s, _ in cur.executed if "UPDATE skills_registry" in s)
    assert "approved_at = now()" in update_sql
    assert "approved_by_user_id = %s" in update_sql


def test_reject_stores_reason_via_parameter():
    from cfo_web.skills_store import PgSkillsRegistryStore

    cur = FakeCursor(fetchone_results=[("review",), SKILL_ROW])
    store = PgSkillsRegistryStore(factory_for(cur))
    store.reject(1, actor_user_id=3, reason="missing tests")
    update_sql, update_params = next(
        (s, p) for s, p in cur.executed if "UPDATE skills_registry" in s
    )
    assert "rejection_reason = %s" in update_sql
    assert "missing tests" in update_params


def test_deprecate_records_deprecator_and_timestamp():
    from cfo_web.skills_store import PgSkillsRegistryStore

    cur = FakeCursor(fetchone_results=[("approved",), SKILL_ROW])
    store = PgSkillsRegistryStore(factory_for(cur))
    store.deprecate(1, actor_user_id=3)
    update_sql = next(s for s, _ in cur.executed if "UPDATE skills_registry" in s)
    assert "deprecated_at = now()" in update_sql
    assert "deprecated_by_user_id = %s" in update_sql


# ---------- PgSkillOptinsStore ------------------------------------------------


def test_pg_optins_optin_insert_on_conflict_do_nothing():
    from cfo_web.skills_store import PgSkillOptinsStore

    cur = FakeCursor()
    conn = FakeConn(cur)
    store = PgSkillOptinsStore(factory_for(cur, conn))
    store.optin(user_id=5, skill_name="prompt-clarify")
    sql, params = cur.executed[0]
    assert "INSERT INTO skill_optins" in sql
    assert "ON CONFLICT" in sql
    assert "DO NOTHING" in sql
    assert params == (5, "prompt-clarify")
    assert conn.committed


def test_pg_optins_optout_deletes_by_compound_key():
    from cfo_web.skills_store import PgSkillOptinsStore

    cur = FakeCursor()
    conn = FakeConn(cur)
    store = PgSkillOptinsStore(factory_for(cur, conn))
    store.optout(user_id=5, skill_name="prompt-clarify")
    sql, params = cur.executed[0]
    assert "DELETE FROM skill_optins" in sql
    assert "user_id = %s AND skill_name = %s" in sql
    assert params == (5, "prompt-clarify")
    assert conn.committed


def test_pg_optins_list_for_user_returns_names_sorted():
    from cfo_web.skills_store import PgSkillOptinsStore

    cur = FakeCursor(fetchall_results=[[("a-skill",), ("b-skill",)]])
    store = PgSkillOptinsStore(factory_for(cur))
    names = store.list_for_user(5)
    assert names == ["a-skill", "b-skill"]
    sql, params = cur.executed[0]
    assert "SELECT skill_name FROM skill_optins" in sql
    assert "WHERE user_id = %s" in sql
    assert "ORDER BY skill_name" in sql
    assert params == (5,)
