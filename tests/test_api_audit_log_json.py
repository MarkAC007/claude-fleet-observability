"""M8 step 5 — GET /api/audit-log returns paginated JSON with filters.

Admin-only. Pydantic-validated query string. Returns
`{rows, total, limit, offset, filters}`. limit ≤ 1000.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from cfo_web import audit_log as audit_mod
from cfo_web.audit_log import AuditLogRow, InMemoryAuditLogStore
from cfo_web.app import app


@pytest.fixture
def admin_headers():
    return {"x-auth-role": "admin", "x-auth-user-id": "1"}


@pytest.fixture
def seeded_audit_store():
    store = InMemoryAuditLogStore()
    audit_mod.set_audit_log_store(store)
    base = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    seed = [
        dict(
            actor_user_id=1, action="brand.update", target_type="brand", target_id="1"
        ),
        dict(
            actor_user_id=2,
            action="mcp_allowlist.create",
            target_type="mcp",
            target_id="ctx7",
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
            actor_user_id=1,
            action="skills_registry.approve",
            target_type="skill",
            target_id="x",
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
    for i, kw in enumerate(seed):
        store.append(**kw)
        store._rows[-1] = AuditLogRow(
            **{**store._rows[-1].__dict__, "at": base + timedelta(minutes=i)},
        )
    yield store
    audit_mod.set_audit_log_store(InMemoryAuditLogStore())


def test_audit_log_default_pagination(seeded_audit_store, admin_headers):
    with TestClient(app) as c:
        r = c.get("/api/audit-log", headers=admin_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 5
    assert body["limit"] == 100
    assert body["offset"] == 0
    assert [row["id"] for row in body["rows"]] == [5, 4, 3, 2, 1]


def test_audit_log_pagination(seeded_audit_store, admin_headers):
    with TestClient(app) as c:
        r = c.get("/api/audit-log?limit=2&offset=2", headers=admin_headers)
    body = r.json()
    assert body["total"] == 5
    assert [row["id"] for row in body["rows"]] == [3, 2]


def test_audit_log_filter_by_actor(seeded_audit_store, admin_headers):
    with TestClient(app) as c:
        r = c.get("/api/audit-log?actor_user_id=2", headers=admin_headers)
    body = r.json()
    assert body["total"] == 2
    assert all(row["actor_user_id"] == 2 for row in body["rows"])


def test_audit_log_filter_by_action_prefix(seeded_audit_store, admin_headers):
    with TestClient(app) as c:
        r = c.get("/api/audit-log?action_prefix=mcp_allowlist.", headers=admin_headers)
    body = r.json()
    assert body["total"] == 2
    assert all(row["action"].startswith("mcp_allowlist.") for row in body["rows"])


def test_audit_log_filter_by_target(seeded_audit_store, admin_headers):
    with TestClient(app) as c:
        r = c.get(
            "/api/audit-log?target_type=mcp&target_id=ctx7", headers=admin_headers
        )
    body = r.json()
    assert body["total"] == 2


def test_audit_log_filter_by_time_range(seeded_audit_store, admin_headers):
    with TestClient(app) as c:
        r = c.get(
            "/api/audit-log",
            params={
                "since": "2026-06-01T12:01:00+00:00",
                "until": "2026-06-01T12:03:00+00:00",
            },
            headers=admin_headers,
        )
    assert r.status_code == 200, r.text
    body = r.json()
    assert [row["id"] for row in body["rows"]] == [4, 3, 2]


def test_audit_log_limit_clamps_to_1000(seeded_audit_store, admin_headers):
    with TestClient(app) as c:
        r = c.get("/api/audit-log?limit=999999", headers=admin_headers)
    assert r.status_code == 422  # Pydantic rejects out-of-range explicitly


def test_audit_log_unknown_query_key_is_422(seeded_audit_store, admin_headers):
    with TestClient(app) as c:
        r = c.get("/api/audit-log?bogus_param=1", headers=admin_headers)
    # extra='forbid' on the query model rejects unknown keys
    assert r.status_code == 422


def test_audit_log_filters_echoed_in_response(seeded_audit_store, admin_headers):
    with TestClient(app) as c:
        r = c.get(
            "/api/audit-log?actor_user_id=1&action_prefix=brand.", headers=admin_headers
        )
    body = r.json()
    assert body["filters"]["actor_user_id"] == 1
    assert body["filters"]["action_prefix"] == "brand."


def test_audit_log_rows_carry_jsonable_at(seeded_audit_store, admin_headers):
    with TestClient(app) as c:
        r = c.get("/api/audit-log?limit=1", headers=admin_headers)
    body = r.json()
    row = body["rows"][0]
    # The at field is an ISO string (datetime serialised by FastAPI/Pydantic)
    assert isinstance(row["at"], str)
    assert "2026-06-01" in row["at"]
