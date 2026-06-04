"""M8 step 11 — Anti: every **admin-gated** router mutation must reach
a `get_audit_log_store().append(...)` call, directly or via a helper.

AST-walks each router file. For every async/def decorated with
`@router.post|put|patch|delete(...)` that is admin-gated (the handler
body — or any same-module helper it calls — invokes `_require_admin(`),
assert it (or one of its helpers) also calls
`get_audit_log_store().append(`.

Why "admin-gated, recursive"? skills.py's transition handlers
(`submit_skill`, `approve_skill`, …) all delegate to `_transition()`,
which is itself admin-gated and audited. Treating them as un-audited
because the literal call lives in the helper would force every handler
to duplicate the gate + the audit call. The recursive check captures the
real shape: the handler is audited iff *the call graph reaching the
admin gate also reaches the audit append*.

The M1/M3 forbidden-symbol scan pattern (memory:pattern) inverted to a
required-call scan.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest


WEB_ROOT = Path(__file__).resolve().parent.parent / "web" / "cfo_web"

ADMIN_ROUTER_FILES = [
    "admin.py",
    "mcp_api.py",
    "skills.py",
    "agent_api.py",
    "users_api.py",
]

MUTATION_DECORATORS = {"post", "put", "patch", "delete"}

# `<file>:<funcname>` of router mutations that are intentionally NOT
# admin-only. Add new entries only with a justification in the PR body.
ALLOWLIST: set[str] = set()


def _is_router_mutation_decorator(dec: ast.expr) -> bool:
    """Return True if dec is `@router.post(...)` / put / patch / delete."""
    call = dec.func if isinstance(dec, ast.Call) else None
    if call is None:
        return False
    if not isinstance(call, ast.Attribute):
        return False
    if call.attr not in MUTATION_DECORATORS:
        return False
    return isinstance(call.value, ast.Name) and call.value.id == "router"


def _module_funcs(tree: ast.Module) -> dict[str, ast.AST]:
    out: dict[str, ast.AST] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out[node.name] = node
    return out


def _called_function_names(func: ast.AST) -> set[str]:
    """Same-module function names called from within `func`."""
    names: set[str] = set()
    for node in ast.walk(func):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            names.add(node.func.id)
    return names


def _direct_calls_audit_append(func: ast.AST) -> bool:
    for node in ast.walk(func):
        if not isinstance(node, ast.Call):
            continue
        callee = node.func
        if not isinstance(callee, ast.Attribute):
            continue
        if callee.attr != "append":
            continue
        cur: ast.AST = callee.value
        while True:
            if (
                isinstance(cur, ast.Call)
                and isinstance(cur.func, ast.Name)
                and cur.func.id == "get_audit_log_store"
            ):
                return True
            if isinstance(cur, ast.Attribute):
                cur = cur.value
            elif isinstance(cur, ast.Call):
                cur = cur.func
            else:
                break
    return False


def _direct_calls_name(func: ast.AST, name: str) -> bool:
    for node in ast.walk(func):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == name
        ):
            return True
    return False


def _reaches(func: ast.AST, predicate, module_funcs: dict[str, ast.AST]) -> bool:
    """True iff `func` or any same-module function it transitively calls
    satisfies `predicate(node)`. Recursion is bounded by the visited set."""
    if predicate(func):
        return True
    visited: set[str] = set()
    stack = list(_called_function_names(func))
    while stack:
        name = stack.pop()
        if name in visited:
            continue
        visited.add(name)
        target = module_funcs.get(name)
        if target is None:
            continue
        if predicate(target):
            return True
        stack.extend(_called_function_names(target) - visited)
    return False


def _collect_audited_mutations(path: Path) -> list[tuple[str, bool]]:
    tree = ast.parse(path.read_text(), filename=str(path))
    funcs = _module_funcs(tree)
    results: list[tuple[str, bool]] = []
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        is_mut = any(_is_router_mutation_decorator(d) for d in node.decorator_list)
        if not is_mut:
            continue
        key = f"{path.name}:{node.name}"
        if key in ALLOWLIST:
            continue
        admin_gated = _reaches(
            node,
            lambda f: _direct_calls_name(f, "_require_admin"),
            funcs,
        )
        if not admin_gated:
            continue
        audited = _reaches(node, _direct_calls_audit_append, funcs)
        results.append((key, audited))
    return results


@pytest.mark.parametrize("file_name", ADMIN_ROUTER_FILES)
def test_every_admin_mutation_writes_audit_log(file_name):
    path = WEB_ROOT / file_name
    assert path.exists(), f"router file missing: {path}"
    audited = _collect_audited_mutations(path)
    assert audited, f"no router mutation decorators found in {file_name}"
    missing = [name for name, ok in audited if not ok]
    assert not missing, (
        f"admin-router mutations in {file_name} missing "
        f"get_audit_log_store().append(): {missing}"
    )


def test_audited_handlers_span_the_full_admin_surface():
    """Sanity: across all five files, ≥10 audited handlers exist.

    Prevents the loop above from going green because all five files
    silently became empty / lost their routes.
    """
    total = 0
    for f in ADMIN_ROUTER_FILES:
        total += len(_collect_audited_mutations(WEB_ROOT / f))
    assert total >= 10, f"only {total} audited admin mutations found"
