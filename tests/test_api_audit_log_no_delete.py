"""M8 step 8 — Anti: no DELETE endpoint on /api/audit-log at any path.

DESIGN §9 retention is **forever**. No admin override; no soft-delete;
no bulk-purge. The absence of the route is the Anti — FastAPI returns
405 Method Not Allowed when a GET path is hit with DELETE.

This guard fires the moment a future PR adds a DELETE handler — that
PR's CI will go red here. (As long as nothing else *adds* DELETE on
/api/audit-log/* the guard stays green.)
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from cfo_web.app import app


ADMIN = {"x-auth-role": "admin", "x-auth-user-id": "1"}


def test_delete_on_audit_log_collection_is_not_allowed():
    with TestClient(app) as c:
        r = c.delete("/api/audit-log", headers=ADMIN)
    assert r.status_code in (404, 405)


def test_delete_on_audit_log_row_is_not_allowed():
    with TestClient(app) as c:
        r = c.delete("/api/audit-log/42", headers=ADMIN)
    assert r.status_code in (404, 405)


def test_no_route_registration_includes_delete_on_audit_log():
    # Belt-and-braces: walk the registered FastAPI routes and assert no
    # DELETE method is registered against any /api/audit-log* path.
    for route in app.routes:
        path = getattr(route, "path", "")
        methods = getattr(route, "methods", None) or set()
        if "audit-log" in path.lower():
            assert "DELETE" not in methods, f"DELETE registered on {path}"
