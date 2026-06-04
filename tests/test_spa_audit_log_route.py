"""M8 step 15 — SPA admin.audit-log.tsx route lands.

rig has no JS execution. We check the structural shape:
  - file exists at the file-routing convention path
  - registers a TanStack route at `/admin/audit-log`
  - imports useQuery + createFileRoute
  - hits the `/api/audit-log` endpoint
  - exposes Export JSON + Export CSV affordances
  - does NOT use dangerouslySetInnerHTML (XSS Anti)
"""

from __future__ import annotations

from pathlib import Path


SPA_ROUTE = (
    Path(__file__).resolve().parent.parent
    / "web"
    / "cfo_web"
    / "ui"
    / "src"
    / "routes"
    / "admin.audit-log.tsx"
)


def test_admin_audit_log_route_exists():
    assert SPA_ROUTE.exists(), f"missing: {SPA_ROUTE}"


def test_admin_audit_log_route_registers_path():
    src = SPA_ROUTE.read_text()
    assert 'path: "/admin/audit-log"' in src


def test_admin_audit_log_route_imports_tanstack():
    src = SPA_ROUTE.read_text()
    assert "@tanstack/react-router" in src
    assert "@tanstack/react-query" in src
    assert "useQuery" in src


def test_admin_audit_log_route_targets_api_endpoint():
    src = SPA_ROUTE.read_text()
    assert "/api/audit-log" in src


def test_admin_audit_log_route_offers_csv_and_json_export():
    src = SPA_ROUTE.read_text()
    # CSV affordance: either an explicit `?format=csv` URL or a
    # URLSearchParams.set("format", "csv") + an Export CSV button.
    assert ("format=csv" in src) or ('"csv"' in src)
    assert ("Export CSV" in src) or ("Download CSV" in src)
    assert ("Export JSON" in src) or ("Download JSON" in src) or ('"json"' in src)


def test_admin_audit_log_route_no_dangerously_set_inner_html():
    src = SPA_ROUTE.read_text()
    assert "dangerouslySetInnerHTML" not in src, (
        "Anti: XSS — the audit-log table renders user-controllable strings; "
        "use React's default escape, never dangerouslySetInnerHTML."
    )
