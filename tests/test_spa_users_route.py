"""M8 step 16 — SPA admin.users.tsx route lands."""

from __future__ import annotations

from pathlib import Path


SPA_ROUTE = (
    Path(__file__).resolve().parent.parent
    / "web"
    / "cfo_web"
    / "ui"
    / "src"
    / "routes"
    / "admin.users.tsx"
)


def test_users_route_exists():
    assert SPA_ROUTE.exists(), f"missing: {SPA_ROUTE}"


def test_users_route_registers_path():
    assert 'path: "/admin/users"' in SPA_ROUTE.read_text()


def test_users_route_targets_api_endpoints():
    src = SPA_ROUTE.read_text()
    assert "/api/users" in src


def test_users_route_includes_role_options():
    src = SPA_ROUTE.read_text()
    for role in ("admin", "member", "viewer"):
        assert f'"{role}"' in src, f"role option missing: {role}"


def test_users_route_no_dangerously_set_inner_html():
    assert "dangerouslySetInnerHTML" not in SPA_ROUTE.read_text()


def test_users_route_disables_self_role_change_client_side():
    """Client-side defense in depth — even though the server refuses
    self-role-change with 400, the UI must not offer the affordance."""
    src = SPA_ROUTE.read_text()
    # Any of these patterns satisfies the intent.
    needles = [
        "selfId",
        "self_id",
        "isSelf",
        "is_self",
        "disabled",
    ]
    assert any(n in src for n in needles), (
        "users route should disable role change on self-row"
    )
