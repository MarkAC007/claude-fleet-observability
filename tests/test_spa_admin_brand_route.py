"""M7 step 11: read-only /admin/brand route in the SPA.

Per DESIGN §15 #10: 'admin UI displays the configured brand and points at
filesystem paths.' M7 ships display-only — no React PUT form in v1.

Source-level structural test (rig has no JS execution):
- src/routes/admin.brand.tsx exists and exports `Route` against `/admin/brand`.
- src/main.tsx imports the route and adds it to the root's children.
- The AdminNav in src/routes/__root.tsx includes a Link to `/admin/brand`.
"""

from __future__ import annotations

from pathlib import Path

UI = Path(__file__).resolve().parent.parent / "web" / "cfo_web" / "ui"
SRC = UI / "src"


def _read(p: Path) -> str:
    return p.read_text()


def test_admin_brand_route_module_exists():
    route = SRC / "routes" / "admin.brand.tsx"
    assert route.is_file(), "src/routes/admin.brand.tsx must exist"
    body = _read(route)
    assert 'createFileRoute("/admin/brand")' in body, (
        "route module must `createFileRoute('/admin/brand')`"
    )


def test_admin_brand_route_fetches_admin_brand_endpoint():
    body = _read(SRC / "routes" / "admin.brand.tsx")
    assert "/api/admin/brand" in body, (
        "admin/brand route must call /api/admin/brand"
    )


def test_admin_brand_route_is_read_only_no_put_or_post():
    """M7 ships display-only; no PUT form in the React UI."""
    body = _read(SRC / "routes" / "admin.brand.tsx")
    # Allow the string 'PUT' inside a comment or type-name; forbid an actual
    # fetch with `method: "PUT"` / `method: 'PUT'` / form `method="put"`.
    forbidden_methods = (
        'method: "PUT"',
        "method: 'PUT'",
        'method: "POST"',
        "method: 'POST'",
        'method="put"',
        'method="post"',
    )
    for needle in forbidden_methods:
        assert needle not in body, (
            f"M7 admin/brand UI must be read-only; found {needle!r}"
        )


def test_main_tsx_registers_admin_brand_route():
    body = _read(SRC / "main.tsx")
    # Both the import and the `addChildren` enrolment.
    assert "admin.brand" in body, (
        "main.tsx must import the admin.brand route"
    )
    assert "AdminBrandRoute" in body, (
        "main.tsx must reference the AdminBrandRoute constant"
    )


def test_root_admin_nav_links_to_admin_brand():
    body = _read(SRC / "routes" / "__root.tsx")
    assert '"/admin/brand"' in body, (
        "AdminNav in __root.tsx must Link to /admin/brand"
    )
