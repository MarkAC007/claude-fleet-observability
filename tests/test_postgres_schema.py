"""Postgres init.sql invariants — the seven §4 tables + critical columns + uniqueness."""

import re
from pathlib import Path

INIT = Path(__file__).resolve().parent.parent / "postgres" / "init.sql"

EXPECTED_TABLES = [
    "users",
    "skills_registry",
    "skill_deployments",
    "mcp_allowlist",
    "audit_log",
    "brand",
    "cc_agent_tokens",
    # M2 additions
    "local_accounts",
    "user_sessions",
]


def _sql():
    return INIT.read_text()


def test_all_seven_tables_present():
    sql = _sql()
    missing = [
        t
        for t in EXPECTED_TABLES
        if not re.search(
            rf"CREATE\s+TABLE(\s+IF\s+NOT\s+EXISTS)?\s+{t}\b", sql, re.IGNORECASE
        )
    ]
    assert not missing, f"missing tables: {missing}"


def _table_block(name: str) -> str:
    sql = _sql()
    m = re.search(
        rf"CREATE\s+TABLE(\s+IF\s+NOT\s+EXISTS)?\s+{name}\s*\((.*?)\)\s*;",
        sql,
        re.DOTALL | re.IGNORECASE,
    )
    assert m, f"CREATE TABLE for {name} not found"
    return m.group(2)


def test_users_has_account_uuid_and_enduser_id_unique_nullable():
    body = _table_block("users")
    # account_uuid and enduser_id columns must exist with UNIQUE and not be NOT NULL.
    for col in ("account_uuid", "enduser_id"):
        col_line = next(
            (ln for ln in body.splitlines() if re.search(rf"\b{col}\b", ln)), None
        )
        assert col_line, f"users.{col} missing"
        assert re.search(r"\bUNIQUE\b", col_line, re.IGNORECASE), (
            f"users.{col} must be UNIQUE; got: {col_line}"
        )
        assert not re.search(r"\bNOT\s+NULL\b", col_line, re.IGNORECASE), (
            f"users.{col} must be nullable (NULL when other identity surface is in use); got: {col_line}"
        )


def test_users_has_email_normalized_indexed():
    sql = _sql()
    body = _table_block("users")
    assert re.search(r"\bemail_normalized\b", body, re.IGNORECASE), (
        "users.email_normalized missing"
    )
    # An index on email_normalized must exist (either inline or via CREATE INDEX).
    assert re.search(
        r"CREATE\s+INDEX[^;]*\bemail_normalized\b", sql, re.IGNORECASE
    ) or re.search(
        r"\bemail_normalized\b[^,]*\b(INDEX|UNIQUE)\b", body, re.IGNORECASE
    ), "users.email_normalized must be indexed"


def test_audit_log_has_before_after_json():
    body = _table_block("audit_log")
    assert re.search(r"\bactor_user_id\b", body, re.IGNORECASE), (
        "audit_log.actor_user_id missing"
    )
    assert re.search(r"\bbefore_json\b", body, re.IGNORECASE), (
        "audit_log.before_json missing"
    )
    assert re.search(r"\bafter_json\b", body, re.IGNORECASE), (
        "audit_log.after_json missing"
    )


def test_local_accounts_table_links_to_users():
    body = _table_block("local_accounts")
    assert re.search(r"\bemail\b[^,]*\bUNIQUE\b", body, re.IGNORECASE), (
        "local_accounts.email must be UNIQUE"
    )
    assert re.search(r"\bemail_normalized\b[^,]*\bUNIQUE\b", body, re.IGNORECASE), (
        "local_accounts.email_normalized must be UNIQUE"
    )
    assert re.search(r"\bpassword_hash\b[^,]*\bNOT\s+NULL\b", body, re.IGNORECASE), (
        "local_accounts.password_hash must be NOT NULL"
    )
    assert re.search(
        r"user_id\s+BIGINT[^,]*REFERENCES\s+users\s*\(\s*id\s*\)", body, re.IGNORECASE
    ), "local_accounts.user_id must FK to users(id)"


def test_user_sessions_table_has_revocation_columns():
    body = _table_block("user_sessions")
    assert re.search(r"user_id\s+BIGINT[^,]*REFERENCES\s+users", body, re.IGNORECASE), (
        "user_sessions.user_id must FK to users"
    )
    assert re.search(r"\btoken_hash\b[^,]*\bUNIQUE\b", body, re.IGNORECASE), (
        "user_sessions.token_hash must be UNIQUE"
    )
    assert re.search(r"\bissued_at\b", body, re.IGNORECASE)
    assert re.search(r"\bexpires_at\b[^,]*\bNOT\s+NULL\b", body, re.IGNORECASE), (
        "user_sessions.expires_at must be NOT NULL"
    )
    assert re.search(r"\brevoked_at\b", body, re.IGNORECASE)


def test_no_tenant_id_anywhere():
    sql = _sql()
    # Strip line comments before checking — we want no `tenant_id` *column*, not
    # a ban on the word itself (the file header explains why we don't ship one).
    stripped = "\n".join(ln.split("--", 1)[0] for ln in sql.splitlines())
    assert not re.search(r"\btenant_id\b", stripped, re.IGNORECASE), (
        "schema must NOT contain a tenant_id column (DESIGN §4: single-org)"
    )
