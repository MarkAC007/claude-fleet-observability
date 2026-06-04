"""M8 step 1 — audit_log Protocol gains query() + count().

The InMemory impl is the unit-test path; the PG impl ships in step 2 with
the same Protocol surface, so any audit_log consumer can target the
Protocol and tests run without a database.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from cfo_web.audit_log import AuditLogRow, InMemoryAuditLogStore


@pytest.fixture
def seeded_store():
    s = InMemoryAuditLogStore()
    base = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    rows = [
        dict(
            actor_user_id=1,
            action="brand.update",
            target_type="brand",
            target_id="1",
            before_json={"org_name": "Old"},
            after_json={"org_name": "New"},
        ),
        dict(
            actor_user_id=1,
            action="mcp_allowlist.create",
            target_type="mcp",
            target_id="ctx7",
            before_json=None,
            after_json={"allowed": True},
        ),
        dict(
            actor_user_id=2,
            action="mcp_allowlist.set_allowed",
            target_type="mcp",
            target_id="ctx7",
            before_json={"allowed": True},
            after_json={"allowed": False},
        ),
        dict(
            actor_user_id=2,
            action="skills_registry.approve",
            target_type="skill",
            target_id="x",
            before_json={"status": "review"},
            after_json={"status": "approved"},
        ),
        dict(
            actor_user_id=1,
            action="users.role_change",
            target_type="user",
            target_id="9",
            before_json={"role": "member"},
            after_json={"role": "admin"},
        ),
    ]
    # Force deterministic timestamps spaced 1 minute apart.
    for i, r in enumerate(rows):
        row = s.append(**r)
        # Replace the time so order tests stay deterministic.
        s._rows[-1] = AuditLogRow(
            id=row.id,
            actor_user_id=row.actor_user_id,
            action=row.action,
            target_type=row.target_type,
            target_id=row.target_id,
            before_json=row.before_json,
            after_json=row.after_json,
            at=base + timedelta(minutes=i),
        )
    return s, base


def test_query_returns_at_desc_by_default(seeded_store):
    store, _base = seeded_store
    rows = store.query(limit=10, offset=0)
    assert [r.id for r in rows] == [5, 4, 3, 2, 1]


def test_query_limit_and_offset(seeded_store):
    store, _base = seeded_store
    rows = store.query(limit=2, offset=0)
    assert [r.id for r in rows] == [5, 4]
    rows = store.query(limit=2, offset=2)
    assert [r.id for r in rows] == [3, 2]


def test_query_filter_by_actor_user_id(seeded_store):
    store, _base = seeded_store
    rows = store.query(actor_user_id=2, limit=10)
    assert [r.actor_user_id for r in rows] == [2, 2]


def test_query_filter_by_action_exact(seeded_store):
    store, _base = seeded_store
    rows = store.query(action="brand.update", limit=10)
    assert len(rows) == 1
    assert rows[0].action == "brand.update"


def test_query_filter_by_action_prefix(seeded_store):
    store, _base = seeded_store
    rows = store.query(action_prefix="mcp_allowlist.", limit=10)
    assert len(rows) == 2
    assert all(r.action.startswith("mcp_allowlist.") for r in rows)


def test_query_filter_by_target_type_and_id(seeded_store):
    store, _base = seeded_store
    rows = store.query(target_type="mcp", target_id="ctx7", limit=10)
    assert len(rows) == 2


def test_query_filter_by_time_range(seeded_store):
    store, base = seeded_store
    # Window: minute 1 through minute 3 inclusive (rows 2,3,4)
    rows = store.query(
        since=base + timedelta(minutes=1), until=base + timedelta(minutes=3), limit=10
    )
    assert [r.id for r in rows] == [4, 3, 2]


def test_query_filter_combines_axes(seeded_store):
    store, _base = seeded_store
    rows = store.query(actor_user_id=1, action_prefix="brand.", limit=10)
    assert len(rows) == 1
    assert rows[0].action == "brand.update"


def test_count_matches_query_total(seeded_store):
    store, _base = seeded_store
    assert store.count() == 5
    assert store.count(actor_user_id=1) == 3
    assert store.count(action_prefix="mcp_allowlist.") == 2
    assert store.count(target_type="mcp") == 2


def test_query_limit_clamps_to_nonnegative(seeded_store):
    store, _base = seeded_store
    assert store.query(limit=0) == []
    with pytest.raises(ValueError):
        store.query(limit=-1)
    with pytest.raises(ValueError):
        store.query(offset=-1)
