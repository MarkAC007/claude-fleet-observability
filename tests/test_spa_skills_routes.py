"""M5 step 15 — SPA admin + catalog routes for skills + MCP.

Structural-only assertions (rig has no JS runtime — memory:architecture).
Test pair (per memory:pattern):
  - source-file presence
  - bundle string-literal presence

Anti: no third-party CDN / Google Fonts / external script in the built
bundle.
"""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ROUTES_DIR = REPO_ROOT / "web" / "cfo_web" / "ui" / "src" / "routes"
DIST_DIR = REPO_ROOT / "web" / "cfo_web" / "static" / "dist"


# ---------- source-file presence -------------------------------------------


def test_admin_skills_route_source_exists():
    assert (ROUTES_DIR / "admin.skills.tsx").exists()


def test_admin_mcp_route_source_exists():
    assert (ROUTES_DIR / "admin.mcp.tsx").exists()


def test_me_skills_route_source_exists():
    assert (ROUTES_DIR / "me.skills.tsx").exists()


def test_admin_skills_references_registry_endpoint():
    text = (ROUTES_DIR / "admin.skills.tsx").read_text()
    assert "/api/skills/registry" in text


def test_admin_mcp_references_mcp_endpoint():
    text = (ROUTES_DIR / "admin.mcp.tsx").read_text()
    assert "/api/mcp/allowlist" in text


def test_me_skills_references_optin_endpoint():
    text = (ROUTES_DIR / "me.skills.tsx").read_text()
    assert "/api/skills/optin" in text


def test_admin_skills_has_approval_queue_tab():
    """The admin approval UI is patterned on GitHub PR review (DESIGN §16 UX
    cliff) — Review tab, Approve button, Reject with reason."""
    text = (ROUTES_DIR / "admin.skills.tsx").read_text()
    assert re.search(r"[Rr]eview", text), (
        "admin.skills.tsx must reference a review/queue concept"
    )
    assert re.search(r"[Aa]pprove", text)
    assert re.search(r"[Rr]eject", text)
    assert "reason" in text, "reject must surface a reason text input"


def test_filterbar_hidden_on_new_admin_and_me_paths():
    """The user/team FilterBar is irrelevant for governance + catalog pages;
    the __root.tsx shell already hides it on /admin/* — extend to /me/*."""
    root = (ROUTES_DIR / "__root.tsx").read_text()
    # admin already covered
    assert "/admin" in root
    # me/* must be hidden too
    assert re.search(r'pathname\.startsWith\(["\']/me', root), (
        "__root.tsx must hide FilterBar on /me/* in addition to /admin/*"
    )


def test_admin_nav_links_to_skills_and_mcp():
    """The AdminNav exposes the new admin areas so the operator can reach them."""
    root = (ROUTES_DIR / "__root.tsx").read_text()
    assert "/admin/skills" in root
    assert "/admin/mcp" in root


# ---------- built bundle -----------------------------------------------------


def _bundle_text() -> str:
    """Concatenate every JS chunk in dist/assets so string-literal searches
    cover code-split entry points equally."""
    if not DIST_DIR.exists():
        return ""
    assets = DIST_DIR / "assets"
    if not assets.exists():
        return ""
    parts: list[str] = []
    for f in sorted(assets.glob("*.js")):
        parts.append(f.read_text(errors="ignore"))
    return "\n".join(parts)


def test_built_bundle_contains_route_strings():
    text = _bundle_text()
    if not text:
        # Allow the test to be informative pre-build; the e2e step rebuilds.
        return
    for needle in ("/api/skills/registry", "/api/mcp/allowlist", "/api/skills/optin"):
        assert needle in text, f"built bundle missing {needle!r}"


def test_built_bundle_has_no_third_party_cdn():
    """Anti: no Google Fonts / unpkg / cdnjs / jsdelivr / cdn.tailwind etc."""
    text = _bundle_text()
    if not text:
        return
    forbidden = [
        "fonts.googleapis.com",
        "fonts.gstatic.com",
        "cdn.jsdelivr.net",
        "cdnjs.cloudflare.com",
        "unpkg.com",
        "cdn.tailwindcss.com",
    ]
    for needle in forbidden:
        assert needle not in text, f"third-party CDN reference forbidden: {needle}"
