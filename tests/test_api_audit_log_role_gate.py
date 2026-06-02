"""M8 step 7 — /api/audit-log is admin-only.

Members and viewers see 403 (not 404) — DESIGN §5 keeps the admin
surface a visible class so non-admins can ask for elevation. Same
shape as the M4 /api/admin/* gate."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from cfo_web import audit_log as audit_mod
from cfo_web.audit_log import InMemoryAuditLogStore
from cfo_web.app import app


@pytest.fixture(autouse=True)
def fresh_store():
    audit_mod.set_audit_log_store(InMemoryAuditLogStore())
    yield


@pytest.mark.parametrize("role", ["viewer", "member"])
def test_non_admin_rejected_on_audit_log_json(role):
    headers = {"x-auth-role": role, "x-auth-user-id": "99"}
    with TestClient(app) as c:
        r = c.get("/api/audit-log", headers=headers)
    assert r.status_code == 403


@pytest.mark.parametrize("role", ["viewer", "member"])
def test_non_admin_rejected_on_audit_log_csv(role):
    headers = {"x-auth-role": role, "x-auth-user-id": "99"}
    with TestClient(app) as c:
        r = c.get("/api/audit-log?format=csv", headers=headers)
    assert r.status_code == 403


def test_unauthenticated_request_rejected():
    with TestClient(app) as c:
        r = c.get("/api/audit-log")
    # Default x-auth-role is "viewer" → 403.
    assert r.status_code == 403


def test_admin_passes_gate():
    headers = {"x-auth-role": "admin", "x-auth-user-id": "1"}
    with TestClient(app) as c:
        r = c.get("/api/audit-log", headers=headers)
    assert r.status_code == 200
