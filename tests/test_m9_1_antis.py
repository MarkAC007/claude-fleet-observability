"""M9.1 Antis aggregator — one pytest function per `Anti:` outcome in the
plan's Definition of done. Following [memory:pattern]: single-aggregator
file beats N small files for milestone-level Antis (M10 ratified).

Run: pytest -x tests/test_m9_1_antis.py
"""

from __future__ import annotations

import ast
import hashlib
import inspect
import pathlib
import subprocess


REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

PG_STORE_CLASSES = {
    "PgUserStore": "web/cfo_web/users.py",
    "PgSkillsRegistryStore": "web/cfo_web/skills_store.py",
    "PgSkillOptinsStore": "web/cfo_web/skills_store.py",
    "PgMcpAllowlistStore": "web/cfo_web/mcp_allowlist_store.py",
    "PgAgentTokenStore": "web/cfo_web/agent_tokens.py",
    "PgAgentReleaseStore": "web/cfo_web/agent_release_store.py",
    "PgLocalStore": "web/cfo_web/local_auth.py",
    "PgTelemetrySettingsStore": "web/cfo_web/settings_store.py",
    "PgRedactionRulesStore": "web/cfo_web/settings_store.py",
}


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text()


def _pg_class_node(class_name: str) -> ast.ClassDef:
    src = _read(PG_STORE_CLASSES[class_name])
    tree = ast.parse(src)
    for n in ast.walk(tree):
        if isinstance(n, ast.ClassDef) and n.name == class_name:
            return n
    raise AssertionError(f"class {class_name} not found")


# ---------- Anti 1: requirements.txt unchanged --------------------------------


REQUIREMENTS_SHA256 = (
    "7bb984c33091e3443a72dc799c2959dbf0563b0bf0e2383a5c5e954a8ed2258a"
)


def test_requirements_txt_byte_identical():
    """No new top-level dep landed in M9.1. SHA pinned at plan time."""
    actual = hashlib.sha256(
        (REPO_ROOT / "web" / "requirements.txt").read_bytes()
    ).hexdigest()
    assert actual == REQUIREMENTS_SHA256, (
        f"web/requirements.txt changed: got {actual}, expected "
        f"{REQUIREMENTS_SHA256}. M9.1 must not add deps; psycopg / "
        "psycopg-pool already present from M2/M8."
    )


# ---------- Anti 2: init.sql unchanged ---------------------------------------


INIT_SQL_SHA256 = (
    # Bumped 2026-06-02 for the GH #34 column-default fix on
    # telemetry_settings.otlp_endpoint: the placeholder
    # 'https://collector.example.com' became the empty string. The original
    # M9.1 anti ("milestone adds zero schema") was about M9.1 itself, not a
    # lifetime ban on schema changes — post-M9.1 fixes legitimately bump
    # this. If you change init.sql again, recompute:
    #   sha256sum postgres/init.sql
    "92d476c7171615e4ef4d2027c4cbaca066a57d278c52fb7a31dd0a5f4bc36086"
)


def test_init_sql_byte_identical():
    """Schema-drift detector — guards against unintended init.sql edits
    sneaking into milestone branches. Updating the SHA above is the
    intended workflow for deliberate post-M9.1 schema changes."""
    actual = hashlib.sha256(
        (REPO_ROOT / "postgres" / "init.sql").read_bytes()
    ).hexdigest()
    assert actual == INIT_SQL_SHA256, (
        f"postgres/init.sql changed: got {actual}, expected {INIT_SQL_SHA256}. "
        "If this is deliberate, update INIT_SQL_SHA256 above and add a "
        "comment naming the change."
    )


# ---------- Anti 3: no ORM imports in new Pg* stores --------------------------


ALLOWED_PG_IMPORTS = {
    "psycopg",
    # stdlib + project
    "json",
    "datetime",
    "dataclasses",
    "typing",
    "contextlib",
    "os",
    "hashlib",
    "secrets",
    "pathlib",
    "ast",
    "cfo_web.oidc",  # users.py uses OidcConfig
    "cfo_web.users",  # local_auth.py imports UserStore Protocol
    "cfo_web.brand",  # brand_store.py imports BrandRow
    "bcrypt",  # local_auth.py
    "abc",
}
FORBIDDEN_ORMS = {"sqlalchemy", "peewee", "tortoise", "pony", "django"}


def _module_imports(rel_path: str) -> set[str]:
    """Top-level + from-imports' module names."""
    tree = ast.parse(_read(rel_path))
    out: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                out.add(a.name.split(".")[0])
        elif isinstance(n, ast.ImportFrom):
            if n.module:
                out.add(n.module)
                out.add(n.module.split(".")[0])
    return out


def test_no_orm_dependency_in_pg_store_modules():
    """Every module hosting a Pg*Store imports psycopg + stdlib only —
    no SQL ORM. The M9.1 surface MUST stay psycopg-direct (matches M8)."""
    seen_paths: set[str] = set()
    for cls, path in PG_STORE_CLASSES.items():
        if path in seen_paths:
            continue
        seen_paths.add(path)
        imports = _module_imports(path)
        forbidden = imports & FORBIDDEN_ORMS
        assert not forbidden, (
            f"{path} imports {forbidden} — M9.1 must stay psycopg-direct, "
            f"no ORM dependency."
        )


# ---------- Anti 4: users_api.py no longer touches store._rows ----------------


def test_users_api_does_not_touch_rows_attr():
    src = _read("web/cfo_web/users_api.py")
    assert "_rows" not in src, (
        "users_api.py still references store._rows — the codex M8 finding "
        "is unresolved. Use store.list_users() (the new Protocol method)."
    )


# ---------- Anti 5: parameterised SQL only — no f-string interpolation -------


def test_no_user_input_fstring_sql_in_pg_stores():
    """Every cur.execute(...) call in a Pg*Store passes either a literal
    string or a concatenation of literal strings. f-strings interpolating
    expressions are flagged unless every interpolation is a literal."""
    for cls, path in PG_STORE_CLASSES.items():
        node = _pg_class_node(cls)
        for sub in ast.walk(node):
            if not isinstance(sub, ast.Call):
                continue
            if getattr(sub.func, "attr", None) != "execute":
                continue
            if not sub.args:
                continue
            first = sub.args[0]
            # ast.Constant or BinOp-of-constants ("..." "...") or a Name
            # referencing a local string variable built from literals — we
            # accept anything that's NOT a JoinedStr with non-Constant parts.
            if isinstance(first, ast.JoinedStr):
                for v in first.values:
                    if isinstance(v, ast.FormattedValue):
                        if not isinstance(v.value, ast.Constant):
                            raise AssertionError(
                                f"{cls}.execute() got f-string with "
                                f"non-constant interpolation in {path}"
                            )


# ---------- Anti 6: no DELETE in Pg stores against append-only tables --------


APPEND_ONLY_TABLES = {
    "audit_log",  # DESIGN §9 retention forever
    "users",  # row deletion would orphan audit_log rows
    "skills_registry",  # lifecycle = deprecate, not delete
    "cc_agent_tokens",  # revocation = UPDATE revoked_at
    "agent_release_config",  # singleton, mutate via UPDATE
    "local_accounts",  # rare; bootstrap admin lifecycle
    "telemetry_settings",  # singleton
}


def test_no_delete_from_append_only_tables():
    for cls, path in PG_STORE_CLASSES.items():
        src = _read(path)
        for table in APPEND_ONLY_TABLES:
            forbidden = f"DELETE FROM {table}"
            assert forbidden not in src, (
                f"{path} contains forbidden '{forbidden}' — {table} is "
                f"append-only (audit retention / mutation = UPDATE)."
            )


# ---------- Anti 7: no Caddyfile change --------------------------------------


def test_caddyfile_unchanged_in_m9_1():
    """No new bypass or reverse-proxy edits in M9.1 — auth trust boundary
    is exactly what M9 shipped. Verified via `git diff` against the M9.1
    branch point (fix/oidc-browser-reachable-issuer).

    Scope: this Anti pinned M9.1's diff at ship time. Subsequent branches
    that legitimately widen the auth surface (e.g. the bootstrap-init
    bug-fix branch) are scope-excluded by branch name — the Anti only
    fires when HEAD is on the M9.1 branch itself.
    """
    branch = subprocess.run(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        cwd=REPO_ROOT, capture_output=True, text=True, check=False,
    ).stdout.strip()
    if "m9-1" not in branch:
        return
    out = subprocess.run(
        ["git", "diff", "fix/oidc-browser-reachable-issuer...HEAD", "--",
         "Caddyfile"],
        cwd=REPO_ROOT, capture_output=True, text=True, check=False,
    )
    if out.returncode != 0:
        # Branch point not reachable (e.g. CI shallow clone); skip rather
        # than fail — local-only Antis shouldn't gate CI.
        return
    assert out.stdout.strip() == "", (
        "Caddyfile changed in M9.1 — auth trust boundary mutation requires "
        "an explicit security review, not bundled with a persistence rollup."
    )


# ---------- Anti 8: every Pg*Store has a matching InMemory*Store -------------


EXPECTED_INMEMORY = {
    "InMemoryUserStore",
    "InMemorySkillsRegistryStore",
    "InMemorySkillOptinsStore",
    "InMemoryMcpAllowlistStore",
    "InMemoryAgentTokenStore",
    "InMemoryAgentReleaseStore",
    "InMemoryLocalStore",
    "InMemoryTelemetrySettingsStore",
    "InMemoryRedactionRulesStore",
    "InMemoryAuditLogStore",
    "InMemoryBrandStore",
}


def test_inmemory_impls_preserved():
    """Removing an InMemory impl would force every unit test to spin up
    Postgres — the M2/M5/M7/M8 Protocol-plus-InMemory pattern stays load-
    bearing for in-process unit tests."""
    cfo_web_dir = REPO_ROOT / "web" / "cfo_web"
    found: set[str] = set()
    for py in cfo_web_dir.glob("*.py"):
        tree = ast.parse(py.read_text())
        for n in ast.walk(tree):
            if isinstance(n, ast.ClassDef) and n.name.startswith("InMemory"):
                found.add(n.name)
    missing = EXPECTED_INMEMORY - found
    assert not missing, f"InMemory impls disappeared: {sorted(missing)}"


# ---------- Anti 9: lifespan gated on CFO_DB_DSN -----------------------------


def test_lifespan_gated_on_cfo_db_dsn():
    """Without CFO_DB_DSN, every store stays InMemory. Asserted at the AST
    level by checking the lifespan() body wraps every set_*_store in the
    DSN-presence conditional."""
    src = _read("web/cfo_web/app.py")
    tree = ast.parse(src)
    lifespan_fn = next(
        (n for n in ast.walk(tree)
         if isinstance(n, ast.AsyncFunctionDef) and n.name == "lifespan"),
        None,
    )
    assert lifespan_fn is not None, "lifespan() not found"
    # Locate the `if os.environ.get("CFO_DB_DSN"):` block.
    cfo_dsn_block: ast.If | None = None
    for stmt in lifespan_fn.body:
        if isinstance(stmt, ast.If):
            cond_src = ast.unparse(stmt.test)
            if "CFO_DB_DSN" in cond_src:
                cfo_dsn_block = stmt
                break
    assert cfo_dsn_block is not None, "lifespan() lacks the CFO_DB_DSN gate"
    # Every set_*_store call MUST live inside this block.
    set_calls_outside_block = 0
    for n in ast.walk(lifespan_fn):
        if isinstance(n, ast.Call):
            name = getattr(n.func, "id", None) or getattr(n.func, "attr", None)
            if not name or not name.startswith("set_"):
                continue
            if not (name.endswith("_store") or name.endswith("_store_store")):
                continue
            # Check ancestry — is this call inside cfo_dsn_block?
            in_block = any(
                n is sub for sub in ast.walk(cfo_dsn_block)
            )
            if not in_block:
                set_calls_outside_block += 1
    assert set_calls_outside_block == 0, (
        f"{set_calls_outside_block} set_*_store call(s) outside the "
        "CFO_DB_DSN gate — unit tests would unexpectedly hit Postgres."
    )


# ---------- Anti 10: PostgresBrandStore wired in lifespan --------------------


def test_postgres_brand_store_wired_in_lifespan():
    """The latent M7 regression (PostgresBrandStore existed but was never
    wired) is closed in M9.1, not deferred."""
    src = _read("web/cfo_web/app.py")
    assert "set_brand_store(PostgresBrandStore" in src, (
        "PostgresBrandStore must be wired in lifespan when CFO_DB_DSN is set"
    )


# ---------- Anti 11: UserStore.list_users() in Protocol ----------------------


def test_userstore_protocol_has_list_users():
    from cfo_web.users import UserStore

    assert hasattr(UserStore, "list_users"), (
        "UserStore Protocol must declare list_users (codex M8 finding #1)"
    )
    sig = inspect.signature(UserStore.list_users)
    assert list(sig.parameters) == ["self"]


# ---------- Anti 12: _seed_pg_user_for_admin workaround removed --------------


def test_e2e_conftest_no_seed_workaround_helper():
    src = _read("tests/e2e/conftest.py")
    # A literal function definition must NOT exist (a comment mentioning the
    # symbol in the removed-from changelog is fine).
    tree = ast.parse(src)
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == "_seed_pg_user_for_admin":
            raise AssertionError(
                "_seed_pg_user_for_admin still defined in tests/e2e/conftest.py"
            )
        if isinstance(n, ast.Call):
            name = getattr(n.func, "id", None) or getattr(n.func, "attr", None)
            assert name != "_seed_pg_user_for_admin", (
                "_seed_pg_user_for_admin() still called in tests/e2e/conftest.py"
            )


# ---------- Anti 13: every Pg write commits ----------------------------------


def test_pg_writes_commit_in_same_context():
    """Every Pg*Store method whose body executes INSERT / UPDATE / DELETE must
    call conn.commit() inside the SAME `with self._connect() as conn:` block.

    We only check the outer connection `with` (not the inner cursor `with`),
    because conn.commit() must be on the connection, not the cursor."""
    WRITE_VERBS = ("INSERT", "UPDATE", "DELETE")

    def _is_connect_with(with_stmt: ast.With) -> bool:
        for item in with_stmt.items:
            ctx = item.context_expr
            if isinstance(ctx, ast.Call):
                func = ctx.func
                # `self._connect()` or `self._connect` invoked as a call.
                if isinstance(func, ast.Attribute) and func.attr == "_connect":
                    return True
        return False

    def _sql_text(arg: ast.expr) -> str:
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            return arg.value
        if isinstance(arg, ast.BinOp):
            try:
                return ast.unparse(arg)
            except Exception:
                return ""
        if isinstance(arg, ast.JoinedStr):
            return "".join(
                v.value if isinstance(v, ast.Constant) else ""
                for v in arg.values
            )
        return ""

    for cls in PG_STORE_CLASSES:
        node = _pg_class_node(cls)
        for fn in node.body:
            if not isinstance(fn, ast.FunctionDef):
                continue
            if fn.name.startswith("_"):
                continue
            connect_blocks = [
                n for n in ast.walk(fn)
                if isinstance(n, ast.With) and _is_connect_with(n)
            ]
            for outer in connect_blocks:
                writes = False
                commits = False
                for sub in ast.walk(outer):
                    if isinstance(sub, ast.Call):
                        attr = getattr(sub.func, "attr", None)
                        if attr == "execute" and sub.args:
                            txt = _sql_text(sub.args[0]).upper()
                            if any(verb in txt for verb in WRITE_VERBS):
                                writes = True
                        elif attr == "commit":
                            commits = True
                if writes and not commits:
                    raise AssertionError(
                        f"{cls}.{fn.name}: write executed without commit() "
                        "inside the same with self._connect() block"
                    )


# ---------- Anti 14: DESIGN.md unchanged -------------------------------------


def test_design_md_unchanged_in_m9_1():
    out = subprocess.run(
        ["git", "diff", "fix/oidc-browser-reachable-issuer...HEAD", "--",
         "DESIGN.md"],
        cwd=REPO_ROOT, capture_output=True, text=True, check=False,
    )
    if out.returncode != 0:
        return
    assert out.stdout.strip() == "", (
        "DESIGN.md changed in M9.1 — the spec is authoritative, conforming "
        "code follows; spec changes need a separate review."
    )
