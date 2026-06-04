"""Anti: every literal event_name in panel source uses the prefixed form.

ClickHouse's `event_name` MATERIALIZED column stores the prefixed form
(`claude_code.tool_result`, …) — querying the unprefixed string silently
returns zero rows ([memory:pattern]). Two enforcement modes:

  1. Direct string literals in panel modules must be the short form (passed
     to ch_query.build() which prepends "claude_code.") OR the prefixed
     form. The short form is the canonical input to the builder.
  2. Any string literal containing one of the unprefixed event names must
     be inside an argument list passed to `ch_query.build(... event_names=...)`.

We enforce (1) by parsing each panel module and walking constant strings.
"""

import ast
from pathlib import Path

import pytest

WEB_PANELS = Path(__file__).resolve().parent.parent / "web" / "cfo_web" / "panels"

PANEL_FILES = sorted(WEB_PANELS.glob("*.py"))

# The Anthropic short names that ch_query.build() prepends "claude_code." to.
SHORT_NAMES = {
    "user_prompt",
    "tool_result",
    "tool_decision",
    "api_request",
    "api_error",
    "api_request_body",
    "api_response_body",
    "hook_execution_start",
    "hook_execution_complete",
    "hook_plugin_metrics",
    "mcp_server_connection",
    "permission_mode_changed",
    "auth",
    "plugin_installed",
    "plugin_loaded",
    "compaction",
}


def _event_names_args(call: ast.Call) -> list[ast.expr] | None:
    for kw in call.keywords:
        if kw.arg == "event_name" or kw.arg == "event_names":
            if isinstance(kw.value, ast.List):
                return kw.value.elts
    return None


def _is_within_build_event_names(node: ast.Constant, tree: ast.AST) -> bool:
    """Return True if node is an element of a `ch_build(... event_names=[...])`."""
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            elts = _event_names_args(n)
            if elts is None:
                continue
            for e in elts:
                if e is node:
                    # Confirm callee is ch_query.build / ch_build.
                    callee = n.func
                    name = (
                        callee.attr
                        if isinstance(callee, ast.Attribute)
                        else (callee.id if isinstance(callee, ast.Name) else "")
                    )
                    return name in {"build", "ch_build"}
    return False


@pytest.mark.parametrize("path", PANEL_FILES, ids=lambda p: p.name)
def test_panel_module_event_names_are_disciplined(path: Path):
    if path.name == "__init__.py":
        return
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            v = node.value
            # Allow the prefixed form anywhere.
            if v.startswith("claude_code."):
                continue
            # Allow the short form only when nested inside ch_build(event_names=...).
            if v in SHORT_NAMES:
                assert _is_within_build_event_names(node, tree), (
                    f"{path.name}: literal {v!r} found outside a ch_query.build(event_names=[...]) "
                    "call. Use the prefixed form or thread through the builder."
                )
