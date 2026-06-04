"""M6 steps 20-22 — SPA routes for cc-agent surfaces.

- /me/connect          — user-facing "Connect this machine" claim flow.
- /admin/agents        — admin inventory of cc_agent_tokens.
- /admin/agents/release — admin edit of agent_release_config.

Anti: no fonts.googleapis.com / cdn.* / unpkg.com strings in any source file
(memory:followup excludes node_modules + dist).
Anti: the routes reference the correct API endpoints by literal string.
"""

from __future__ import annotations

from pathlib import Path


SRC = (
    Path(__file__).resolve().parent.parent / "web" / "cfo_web" / "ui" / "src" / "routes"
)


def _read(name: str) -> str:
    p = SRC / name
    assert p.exists(), f"route file missing: {p}"
    return p.read_text()


def test_me_connect_route_present_and_calls_endpoints():
    text = _read("me.connect.tsx")
    assert (
        "/api/agent/connect-code" in text
    ), "me.connect.tsx must POST /api/agent/connect-code on Issue button"
    assert (
        "/api/agent/tokens" in text
    ), "me.connect.tsx must list the user's machines via /api/agent/tokens"


def test_admin_agents_route_present_and_calls_endpoints():
    text = _read("admin.agents.tsx")
    assert (
        "/api/agent/tokens" in text
    ), "admin.agents.tsx must list cc_agent_tokens via /api/agent/tokens"


def test_admin_agents_release_route_present_and_calls_endpoints():
    text = _read("admin.agents.release.tsx")
    assert (
        "/api/agent/release" in text
    ), "admin.agents.release.tsx must read+write /api/agent/release"
    # PUT — admin-only mutation.
    assert (
        "PUT" in text or 'method: "PUT"' in text or "method: 'PUT'" in text
    ), "admin.agents.release.tsx must PUT to /api/agent/release on save"


def test_no_cdn_strings_in_agent_route_sources():
    """memory:followup — exclude node_modules + dist when checking for CDN
    strings. Source files under src/ MUST stay self-hosted."""

    forbidden = ("fonts.googleapis.com", "unpkg.com", "cdn.jsdelivr.net")
    for name in ("me.connect.tsx", "admin.agents.tsx", "admin.agents.release.tsx"):
        text = _read(name)
        for bad in forbidden:
            assert bad not in text, f"{name} references CDN {bad!r}"
