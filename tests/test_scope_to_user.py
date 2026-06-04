"""scope_to_user() — DESIGN §5 query injector.

The hard contract: filters resolve on the immutable telemetry-join key
(account_uuid OR enduser_id), NEVER on email. The structural test at the
bottom enforces this at the AST level.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path


from cfo_web.scope import AuthCtx, scope_to_user


@dataclass
class Ctx:
    role: str
    account_uuid: str | None = None
    enduser_id: str | None = None


def test_admin_query_unchanged():
    sql, params = scope_to_user("SELECT * FROM claude_events", AuthCtx(role="admin"))
    assert sql == "SELECT * FROM claude_events"
    assert params == {}


def test_member_with_account_uuid_appends_filter():
    sql, params = scope_to_user(
        "SELECT * FROM claude_events",
        AuthCtx(role="member", account_uuid="acc_01H2X3Y4Z"),
    )
    assert sql == "SELECT * FROM claude_events WHERE account_uuid = :join_key"
    assert params == {"join_key": "acc_01H2X3Y4Z"}


def test_member_with_enduser_id_appends_filter():
    sql, params = scope_to_user(
        "SELECT * FROM claude_events",
        AuthCtx(role="member", enduser_id="alice@example.com"),
    )
    assert sql == "SELECT * FROM claude_events WHERE enduser_id = :join_key"
    assert params == {"join_key": "alice@example.com"}


def test_viewer_with_account_uuid_same_as_member():
    sql, params = scope_to_user(
        "SELECT * FROM claude_events",
        AuthCtx(role="viewer", account_uuid="acc_X"),
    )
    assert sql == "SELECT * FROM claude_events WHERE account_uuid = :join_key"
    assert params == {"join_key": "acc_X"}


def test_unlinked_member_sees_nothing():
    sql, params = scope_to_user("SELECT * FROM claude_events", AuthCtx(role="member"))
    assert sql == "SELECT * FROM claude_events WHERE FALSE"
    assert params == {}


def test_query_with_existing_where_chains_with_and():
    """If the caller already added filters, scope_to_user joins via AND."""
    sql, params = scope_to_user(
        "SELECT * FROM claude_events WHERE event_name = :en",
        AuthCtx(role="member", account_uuid="acc_X"),
    )
    assert sql == (
        "SELECT * FROM claude_events WHERE event_name = :en "
        "AND account_uuid = :join_key"
    )
    assert params == {"join_key": "acc_X"}


def test_account_uuid_wins_when_both_set():
    """Defensive: only one of account_uuid / enduser_id should be set per user,
    but if both arrive on the context, prefer account_uuid (the OAuth path)."""
    sql, params = scope_to_user(
        "SELECT * FROM x",
        AuthCtx(role="member", account_uuid="acc", enduser_id="ignored@x.com"),
    )
    assert "account_uuid" in sql
    assert "enduser_id" not in sql
    assert params["join_key"] == "acc"


def test_email_in_ctx_is_ignored(monkeypatch):
    """Anti: email must never influence the query, even if upstream code
    accidentally puts it on the ctx."""
    ctx = AuthCtx(role="member", account_uuid=None, enduser_id=None)
    # Stash an email attribute via setattr (the dataclass doesn't declare one).
    object.__setattr__(ctx, "email", "alice@example.com")
    sql, params = scope_to_user("SELECT * FROM x", ctx)
    assert "alice" not in sql
    assert "email" not in sql.lower()
    assert "alice" not in str(params)


# ---------------- structural / AST tests ----------------

SCOPE_PATH = Path(__file__).resolve().parent.parent / "web" / "cfo_web" / "scope.py"


def _module() -> ast.Module:
    return ast.parse(SCOPE_PATH.read_text())


def test_scope_module_never_references_email_identifier():
    """No Name node named 'email' (or variants) anywhere in scope.py."""
    forbidden = {"email", "email_normalized", "user_email"}
    found = []
    for node in ast.walk(_module()):
        if isinstance(node, ast.Name) and node.id in forbidden:
            found.append(node.id)
        if isinstance(node, ast.Attribute) and node.attr in forbidden:
            found.append(node.attr)
    assert not found, f"scope.py must never reference email identifiers; found {found}"


def test_scope_module_never_contains_email_string_literal():
    """No string constant containing 'email' anywhere in scope.py."""
    bad = []
    for node in ast.walk(_module()):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if "email" in node.value.lower():
                bad.append(node.value)
    assert not bad, (
        f"scope.py must never contain an 'email' string literal; found {bad}"
    )
