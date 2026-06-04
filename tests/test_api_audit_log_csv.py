"""M8 step 6 — GET /api/audit-log?format=csv returns text/csv with
stdlib-quoted cells and OWASP formula-injection guard (apostrophe prefix
on cells starting with `=`, `+`, `-`, `@`, `\\t`, `\\r`).
"""

from __future__ import annotations

import csv
import io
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
def audit_store_with_dangerous_cells():
    store = InMemoryAuditLogStore()
    audit_mod.set_audit_log_store(store)
    base = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
    seed = [
        dict(
            actor_user_id=1, action="brand.update", target_type="brand", target_id="1"
        ),
        dict(
            actor_user_id=2, action="=CMD()|notepad", target_type="evil", target_id="x"
        ),
        dict(actor_user_id=3, action="-2+3", target_type="mcp", target_id="ctx7"),
        dict(actor_user_id=4, action="+SUM(1,2)", target_type="mcp", target_id="ctx8"),
        dict(actor_user_id=5, action="@cmd", target_type="mcp", target_id="ctx9"),
    ]
    for i, kw in enumerate(seed):
        store.append(**kw)
        store._rows[-1] = AuditLogRow(
            **{**store._rows[-1].__dict__, "at": base + timedelta(minutes=i)},
        )
    yield store
    audit_mod.set_audit_log_store(InMemoryAuditLogStore())


def test_csv_export_content_type(audit_store_with_dangerous_cells, admin_headers):
    with TestClient(app) as c:
        r = c.get("/api/audit-log?format=csv", headers=admin_headers)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert "audit-log.csv" in r.headers.get("content-disposition", "")


def test_csv_export_has_header_row(audit_store_with_dangerous_cells, admin_headers):
    with TestClient(app) as c:
        r = c.get("/api/audit-log?format=csv", headers=admin_headers)
    reader = csv.reader(io.StringIO(r.text))
    rows = list(reader)
    assert rows[0] == [
        "id",
        "actor_user_id",
        "action",
        "target_type",
        "target_id",
        "before_json",
        "after_json",
        "at",
    ]


def test_csv_export_row_count_matches_query(
    audit_store_with_dangerous_cells, admin_headers
):
    with TestClient(app) as c:
        r = c.get("/api/audit-log?format=csv", headers=admin_headers)
    reader = csv.reader(io.StringIO(r.text))
    rows = list(reader)
    # header + 5 data rows
    assert len(rows) == 6


def test_csv_export_formula_injection_guard(
    audit_store_with_dangerous_cells, admin_headers
):
    with TestClient(app) as c:
        r = c.get("/api/audit-log?format=csv", headers=admin_headers)
    reader = csv.reader(io.StringIO(r.text))
    rows = list(reader)
    # Find the action column index and assert every action that started
    # with a danger char is now apostrophe-prefixed.
    header = rows[0]
    a_col = header.index("action")
    actions = [r[a_col] for r in rows[1:]]
    # The benign action "brand.update" must NOT be prefixed.
    assert "brand.update" in actions
    # All four dangerous actions must be prefixed with a single apostrophe.
    assert "'=CMD()|notepad" in actions
    assert "'-2+3" in actions
    assert "'+SUM(1,2)" in actions
    assert "'@cmd" in actions


def test_csv_export_filters_apply(audit_store_with_dangerous_cells, admin_headers):
    with TestClient(app) as c:
        r = c.get(
            "/api/audit-log",
            params={"format": "csv", "actor_user_id": "1"},
            headers=admin_headers,
        )
    reader = csv.reader(io.StringIO(r.text))
    rows = list(reader)
    assert len(rows) == 2  # header + 1
    assert rows[1][1] == "1"  # actor_user_id column


def test_csv_export_dataframe_json_dumps_dicts(admin_headers):
    store = InMemoryAuditLogStore()
    audit_mod.set_audit_log_store(store)
    store.append(
        actor_user_id=1,
        action="brand.update",
        target_type="brand",
        target_id="1",
        before_json={"org_name": "Old"},
        after_json={"org_name": "New"},
    )
    try:
        with TestClient(app) as c:
            r = c.get("/api/audit-log?format=csv", headers=admin_headers)
        reader = csv.reader(io.StringIO(r.text))
        rows = list(reader)
        before_col = rows[0].index("before_json")
        after_col = rows[0].index("after_json")
        # JSON-encoded as a compact string, deterministic key order.
        assert rows[1][before_col] == '{"org_name":"Old"}'
        assert rows[1][after_col] == '{"org_name":"New"}'
    finally:
        audit_mod.set_audit_log_store(InMemoryAuditLogStore())
