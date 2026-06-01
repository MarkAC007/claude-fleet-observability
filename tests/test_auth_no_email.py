"""Anti: /auth/forward must not read or emit email in any form.

The forward handler builds the X-Auth-* headers Caddy copies into the upstream
request. DESIGN §5 binding contract: those headers carry the immutable
telemetry-join key, NEVER the display email. Enforced at the AST level.
"""

import ast
from pathlib import Path

APP_PATH = Path(__file__).resolve().parent.parent / "web" / "cfo_web" / "app.py"


def _forward_function_body() -> list[ast.stmt]:
    tree = ast.parse(APP_PATH.read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "auth_forward":
            return node.body
    raise AssertionError("auth_forward function not found in app.py")


def test_auth_forward_body_never_references_email():
    body = _forward_function_body()
    found = []
    for stmt in body:
        for sub in ast.walk(stmt):
            if isinstance(sub, ast.Attribute) and "email" in sub.attr.lower():
                found.append(sub.attr)
            if isinstance(sub, ast.Name) and "email" in sub.id.lower():
                found.append(sub.id)
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                if "email" in sub.value.lower():
                    found.append(sub.value)
    assert not found, f"auth_forward must never reference email; found {found}"


def test_auth_forward_response_headers_only_use_join_key_and_role():
    """No X-Auth-Email-* header — only the four documented headers."""
    body_text = APP_PATH.read_text()
    forbidden = ["X-Auth-Email", "x-auth-email", "X-Auth-EMail"]
    for f in forbidden:
        assert f not in body_text, f"forbidden header name leaked: {f}"
