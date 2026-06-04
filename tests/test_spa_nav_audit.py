"""M8 step 17 — __root.tsx exposes nav entries for the two new admin
routes (`/admin/audit-log` and `/admin/users`)."""

from __future__ import annotations

from pathlib import Path


ROOT = (
    Path(__file__).resolve().parent.parent
    / "web"
    / "cfo_web"
    / "ui"
    / "src"
    / "routes"
    / "__root.tsx"
)


def test_admin_nav_links_to_audit_log():
    src = ROOT.read_text()
    assert 'to="/admin/audit-log"' in src


def test_admin_nav_links_to_users():
    src = ROOT.read_text()
    assert 'to="/admin/users"' in src
