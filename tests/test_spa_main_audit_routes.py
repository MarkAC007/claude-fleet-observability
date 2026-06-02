"""M8 step 18 — main.tsx wires the new routes into the TanStack routeTree
AND, when a built dist/ exists, the bundle contains the literal route
paths. Same pattern as M3/M7 (memory:pattern — Vite bundle string-literal
checks for routes; component class names are mangled, route literals are
not).
"""

from __future__ import annotations

from pathlib import Path

import pytest


UI = Path(__file__).resolve().parent.parent / "web" / "cfo_web" / "ui"
MAIN = UI / "src" / "main.tsx"
DIST = Path(__file__).resolve().parent.parent / "web" / "cfo_web" / "static" / "dist"


def test_main_imports_audit_log_route():
    src = MAIN.read_text()
    assert 'from "./routes/admin.audit-log"' in src
    assert "AdminAuditLogRoute" in src


def test_main_imports_users_route():
    src = MAIN.read_text()
    assert 'from "./routes/admin.users"' in src
    assert "AdminUsersRoute" in src


def test_main_route_tree_enrols_both_routes():
    src = MAIN.read_text()
    # Both constants must appear inside the addChildren([...]) array.
    needle = "addChildren("
    idx = src.find(needle)
    assert idx >= 0
    end = src.find("])", idx)
    tree = src[idx:end]
    assert "AdminAuditLogRoute" in tree
    assert "AdminUsersRoute" in tree


@pytest.mark.skipif(not DIST.is_dir(), reason="SPA dist/ not built yet")
def test_dist_bundle_contains_new_route_literals():
    """When the SPA has been rebuilt, the bundle JS contains the literal
    paths. Skips when dist is absent (unit-only runs)."""
    js_files = list(DIST.rglob("*.js"))
    assert js_files, "dist/ exists but contains no JS"
    paths_to_find = {"/admin/audit-log", "/admin/users"}
    found: set[str] = set()
    for p in js_files:
        body = p.read_text(errors="ignore")
        for needle in paths_to_find:
            if needle in body:
                found.add(needle)
    missing = paths_to_find - found
    assert not missing, (
        f"dist bundle exists but does not contain {sorted(missing)} — "
        "the SPA has been built since M7 but without M8's route additions."
    )
