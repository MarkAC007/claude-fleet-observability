"""M4 step 15 — SPA admin routes (telemetry / cowork / redaction).

Source-level invariants:

- Three route components live under `routes/`: admin.telemetry.tsx,
  admin.cowork.tsx, admin.redaction.tsx (TanStack Router file-routing
  convention with a flat `admin.<segment>.tsx` layout).
- `main.tsx` registers all three under the root.
- The root shell hides the user/team FilterBar on /admin/* routes
  (`role !== 'admin'` already hides it, but admin pages shouldn't show
  the filter UI even for admins).
- Each route component references the corresponding admin endpoint path
  (`/api/admin/telemetry-settings`, `/api/admin/cowork-config`,
  `/api/admin/redaction/...`).

Anti — no third-party CDN host appears in any admin route file.
"""

from __future__ import annotations

from pathlib import Path

UI_SRC = Path(__file__).resolve().parent.parent / "web" / "cfo_web" / "ui" / "src"
ROUTES = UI_SRC / "routes"


ADMIN_ROUTES = {
    "admin.telemetry.tsx": ("/api/admin/telemetry-settings", "managed-settings"),
    "admin.cowork.tsx": ("/api/admin/cowork-config",),
    "admin.redaction.tsx": ("/api/admin/redaction",),
}


def test_admin_route_files_exist():
    for name in ADMIN_ROUTES:
        assert (ROUTES / name).exists(), f"missing route file: {ROUTES / name}"


def test_admin_routes_register_admin_path():
    """Each admin route file calls createFileRoute('/admin/<segment>')."""
    expected = {
        "admin.telemetry.tsx": "/admin/telemetry",
        "admin.cowork.tsx": "/admin/cowork",
        "admin.redaction.tsx": "/admin/redaction",
    }
    for name, path in expected.items():
        text = (ROUTES / name).read_text()
        assert path in text, f"{name} must register route {path!r}; got:\n{text[:200]}"


def test_admin_routes_call_their_endpoints():
    for name, fragments in ADMIN_ROUTES.items():
        text = (ROUTES / name).read_text()
        for f in fragments:
            assert f in text, f"{name} must reference {f!r}"


def test_main_tsx_registers_admin_routes():
    text = (UI_SRC / "main.tsx").read_text()
    for chunk in (
        "admin.telemetry",
        "admin.cowork",
        "admin.redaction",
    ):
        assert chunk in text, f"main.tsx missing route import for {chunk!r}"


def test_no_third_party_cdn_in_admin_routes():
    """Anti — same rule as test_spa_no_cdn but called out for the admin set."""
    bad = (
        "fonts.googleapis.com",
        "cdn.jsdelivr.net",
        "unpkg.com",
        "cdnjs.cloudflare.com",
    )
    for name in ADMIN_ROUTES:
        text = (ROUTES / name).read_text()
        for b in bad:
            assert b not in text, f"{name}: contains {b}"


def test_root_hides_filter_bar_on_admin_routes():
    """Avoid showing the user/team FilterBar above the admin pages — it's
    irrelevant for org-wide config UIs."""
    root = (ROUTES / "__root.tsx").read_text()
    # The root must consult the pathname when deciding to render the bar.
    # Tolerate either an explicit "/admin" check or routing-context API.
    assert "/admin" in root or "location.pathname" in root or "useLocation" in root, (
        "__root.tsx must hide the FilterBar on /admin/* routes"
    )
