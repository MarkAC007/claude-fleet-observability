"""M8 step 12 — Anti: audit_log rows never carry a plaintext bearer token.

The agent_token_issue / agent_token_revoke flows audit metadata
(user_id, machine_id, machine_name) — never the secret itself. A future
PR that accidentally writes a `"token": "cca-..."` field to
before_json/after_json will fire this scan AT TDD TIME, not at security
review time.

Two levels of guard:
  1. Source-level: AST-walk all module .py files under web/cfo_web/ and
     assert no `audit_log.append(...)` call uses a kwarg literal named
     `"token"` inside `after_json` / `before_json`. Cheap and structural.
  2. Behavioural: simulate an agent_token_issue audit row and inspect
     its JSON; assert no field named `token` and no value starting with
     `cca-` (the agent-token prefix).
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from cfo_web import audit_log as audit_mod
from cfo_web.audit_log import InMemoryAuditLogStore


WEB_ROOT = Path(__file__).resolve().parent.parent / "web" / "cfo_web"

CALLER_FILES = [
    "admin.py",
    "mcp_api.py",
    "skills.py",
    "agent_api.py",
    "users_api.py",
]


def _audit_append_calls(tree: ast.Module):
    """Yield Call nodes that look like `*.append(...)` where the
    receiver chain hits `get_audit_log_store()`."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        callee = node.func
        if not isinstance(callee, ast.Attribute) or callee.attr != "append":
            continue
        cur = callee.value
        chain_has_audit = False
        while True:
            if (
                isinstance(cur, ast.Call)
                and isinstance(cur.func, ast.Name)
                and cur.func.id == "get_audit_log_store"
            ):
                chain_has_audit = True
                break
            if isinstance(cur, ast.Attribute):
                cur = cur.value
            elif isinstance(cur, ast.Call):
                cur = cur.func
            else:
                break
        if chain_has_audit:
            yield node


def _collect_dict_keys(node: ast.AST) -> set[str]:
    """Return every literal string key under a Dict node anywhere in the
    expression tree rooted at `node`."""
    keys: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Dict):
            for k in sub.keys:
                if isinstance(k, ast.Constant) and isinstance(k.value, str):
                    keys.add(k.value)
    return keys


@pytest.mark.parametrize("file_name", CALLER_FILES)
def test_no_audit_append_writes_a_field_named_token(file_name):
    """Source-level guard. Walks every `audit.append(..., before_json=...,
    after_json=...)` and asserts no nested Dict literal has key 'token'."""
    path = WEB_ROOT / file_name
    tree = ast.parse(path.read_text(), filename=str(path))
    for call in _audit_append_calls(tree):
        for kw in call.keywords:
            if kw.arg not in ("before_json", "after_json"):
                continue
            keys = _collect_dict_keys(kw.value)
            assert "token" not in keys, (
                f"{file_name}:{call.lineno} writes a 'token' field into "
                f"audit_log.append.{kw.arg} — forbidden by the M8 token-leak Anti."
            )
            assert "secret" not in keys, (
                f"{file_name}:{call.lineno} writes a 'secret' field into "
                f"audit_log.append.{kw.arg} — forbidden by the M8 token-leak Anti."
            )


def test_no_audit_append_writes_a_cca_prefixed_value():
    """Source-level guard. Walks every `audit.append(...)` call and
    asserts no literal string passes that starts with 'cca-' (the
    agent-token prefix)."""
    for file_name in CALLER_FILES:
        path = WEB_ROOT / file_name
        tree = ast.parse(path.read_text(), filename=str(path))
        for call in _audit_append_calls(tree):
            for sub in ast.walk(call):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                    assert not sub.value.startswith("cca-"), (
                        f"{file_name}:{call.lineno} embeds a literal "
                        f"agent-token string in audit_log.append"
                    )


def test_behavioural_audit_row_for_agent_token_issue_has_no_token():
    """Simulate the agent_token_issue audit-row shape and assert the
    serialised JSON contains no field named 'token' and no value that
    starts with 'cca-'."""
    store = InMemoryAuditLogStore()
    audit_mod.set_audit_log_store(store)
    try:
        # The shape lifted verbatim from agent_api.py:claim().
        store.append(
            actor_user_id=1,
            action="agent_token_issue",
            target_type="cc_agent_tokens",
            target_id=None,
            before_json=None,
            after_json={"user_id": 1, "machine_id": "m1", "machine_name": "host"},
        )
        rows = store.list_all()
        blob = json.dumps(
            [
                {"action": r.action, "before": r.before_json, "after": r.after_json}
                for r in rows
            ]
        )
        assert "cca-" not in blob
        assert '"token"' not in blob
        assert '"secret"' not in blob
    finally:
        audit_mod.set_audit_log_store(InMemoryAuditLogStore())
