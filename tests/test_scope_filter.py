"""scope_to_filter — authz mutation on FilterSpec.

DESIGN §5: admin → identity, non-admin → forced-scope to own join key
(account_uuid OR enduser_id, never email). Non-admin cannot widen scope by
passing `?user=` for a different identity — their forced scope overwrites the
incoming spec's identity lists.
"""

from __future__ import annotations

from cfo_web.filters import FilterSpec
from cfo_web.scope import AuthCtx, scope_to_filter


def test_admin_spec_unchanged():
    spec = FilterSpec(account_uuids=["acc_X"], team="platform")
    out = scope_to_filter(spec, AuthCtx(role="admin"))
    assert out is spec
    assert out.account_uuids == ["acc_X"]


def test_member_with_account_uuid_overwrites_identity():
    incoming = FilterSpec(account_uuids=["acc_OTHER"])  # attempt to widen
    out = scope_to_filter(
        incoming, AuthCtx(role="member", account_uuid="acc_SELF")
    )
    assert out.account_uuids == ["acc_SELF"]
    assert out.enduser_ids == []
    assert out.deny_all is False


def test_member_with_enduser_id_overwrites_identity():
    incoming = FilterSpec(enduser_ids=["alice@example.com"])  # widen attempt
    out = scope_to_filter(
        incoming, AuthCtx(role="member", enduser_id="self@example.com")
    )
    assert out.enduser_ids == ["self@example.com"]
    assert out.account_uuids == []
    assert out.deny_all is False


def test_viewer_with_account_uuid_same_as_member():
    incoming = FilterSpec()
    out = scope_to_filter(
        incoming, AuthCtx(role="viewer", account_uuid="acc_V")
    )
    assert out.account_uuids == ["acc_V"]
    assert out.deny_all is False


def test_member_without_telemetry_link_denies_all():
    incoming = FilterSpec()
    out = scope_to_filter(incoming, AuthCtx(role="member"))
    assert out.deny_all is True
    assert out.account_uuids == []
    assert out.enduser_ids == []


def test_member_preserves_non_identity_filters():
    incoming = FilterSpec(team="platform", app_entrypoint="cli", source="claude_code")
    out = scope_to_filter(
        incoming, AuthCtx(role="member", account_uuid="acc_M")
    )
    assert out.account_uuids == ["acc_M"]
    assert out.team == "platform"
    assert out.app_entrypoint == "cli"
    assert out.source == "claude_code"


# --- PR #3: team-filter interaction with non-admin scope.


def test_non_admin_in_team_sees_only_own_data():
    """Codex review HIGH#1(b): non-admin asking for a team they ARE in
    must still be scoped to their own identity (§5 contract holds),
    not to the whole team."""
    from cfo_web.filters import FilterSpec
    from cfo_web.scope import AuthCtx, scope_to_filter

    spec = FilterSpec(
        team_filter="engineering",
        account_uuids=["acc_alice", "acc_bob"],
    )
    out = scope_to_filter(
        spec, AuthCtx(role="member", account_uuid="acc_alice"),
    )
    assert out.deny_all is False
    assert out.account_uuids == ["acc_alice"]


def test_non_admin_not_in_team_denied():
    """Codex review HIGH#1(b): a non-admin asking for a team they're NOT
    in must deny_all — otherwise the panel silently returns their own
    data, misleading them into thinking that's the team's data."""
    from cfo_web.filters import FilterSpec
    from cfo_web.scope import AuthCtx, scope_to_filter

    spec = FilterSpec(
        team_filter="research",
        account_uuids=["acc_alice", "acc_bob"],
    )
    out = scope_to_filter(
        spec, AuthCtx(role="member", account_uuid="acc_carol"),
    )
    assert out.deny_all is True
    assert out.account_uuids == []
    assert out.enduser_ids == []


def test_non_admin_in_team_via_enduser_id_sees_only_own_data():
    """Same as the account_uuid case but for an enduser_id (non-OAuth)
    user in a team that contains both identity types."""
    from cfo_web.filters import FilterSpec
    from cfo_web.scope import AuthCtx, scope_to_filter

    spec = FilterSpec(
        team_filter="mixed",
        account_uuids=["acc_alice"],
        enduser_ids=["carol@x"],
    )
    out = scope_to_filter(
        spec, AuthCtx(role="member", enduser_id="carol@x"),
    )
    assert out.deny_all is False
    assert out.enduser_ids == ["carol@x"]
    assert out.account_uuids == []


# --- AST guard: scope.py must not reference 'email' anywhere (display-only column).


def test_scope_module_source_never_references_email():
    import ast
    from pathlib import Path

    src_path = (
        Path(__file__).resolve().parent.parent / "web" / "cfo_web" / "scope.py"
    )
    tree = ast.parse(src_path.read_text())
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and "email" in node.id.lower():
            found.append(node.id)
        elif isinstance(node, ast.Attribute) and "email" in node.attr.lower():
            found.append(node.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if "email" in node.value.lower():
                found.append(node.value)
    assert not found, f"scope.py must never reference email; found: {found}"
