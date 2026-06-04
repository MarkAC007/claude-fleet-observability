"""Anti: panel + query-builder modules never reference 'email'.

DESIGN §5 binding contract: identity-bearing queries use account_uuid /
enduser_id only. Email is display-only and lives on the users table for
LOOKUP purposes (via parse_query). It MUST NOT appear in any executed
query path.

Scope of this scan:
  - cfo_web/ch_query.py       (query builder)
  - cfo_web/prom_query.py     (query builder)
  - cfo_web/scope.py          (authz)
  - cfo_web/panels/*.py       (every panel)

Allowed: cfo_web/filters.py + cfo_web/users.py + cfo_web/oidc.py +
cfo_web/local_auth.py + cfo_web/app.py — these are the lookup, OIDC, and
local-auth boundaries where email enters the system before being resolved.
"""

import ast
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "web" / "cfo_web"

SCANNED = [
    WEB / "ch_query.py",
    WEB / "prom_query.py",
    WEB / "scope.py",
    *sorted((WEB / "panels").glob("*.py")),
]


@pytest.mark.parametrize("path", SCANNED, ids=lambda p: str(p.relative_to(WEB)))
def test_no_email_in_module(path: Path):
    if path.name == "__init__.py":
        return
    tree = ast.parse(path.read_text())
    leaks: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and "email" in node.id.lower():
            leaks.append(f"Name:{node.id}")
        elif isinstance(node, ast.Attribute) and "email" in node.attr.lower():
            leaks.append(f"Attr:{node.attr}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if "email" in node.value.lower():
                leaks.append(f"Str:{node.value!r}")
        elif isinstance(node, ast.alias) and "email" in (node.name or "").lower():
            leaks.append(f"Import:{node.name}")
    assert not leaks, (
        f"{path.relative_to(WEB)} must never reference email; found: {leaks}"
    )


def test_no_smtplib_or_email_stdlib_import():
    """Defensive: no panel/query module imports email stdlib or smtplib."""
    for path in SCANNED:
        if path.name == "__init__.py":
            continue
        src = path.read_text()
        for forbidden in (
            "import smtplib",
            "import email",
            "from email",
            "from smtplib",
        ):
            assert forbidden not in src, (
                f"{path.relative_to(WEB)} must not import {forbidden!r}"
            )
