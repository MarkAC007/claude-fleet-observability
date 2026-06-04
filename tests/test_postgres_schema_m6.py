"""M6 Postgres schema invariants — cc_agent_tokens machine binding +
cc_agent_claim_codes table + agent_release_config singleton.

DESIGN §5 (cc-agent token: machine-bound, browser-OAuth-style claim flow)
and §11 (/api/users/... cc-agent token surface). M6 extends the M1-defined
`cc_agent_tokens` table with the machine-binding columns and adds two new
tables: `cc_agent_claim_codes` (one-time-code claim flow) and the
singleton `agent_release_config` (release pointer the agent polls).

Anti: tokens MUST be stored as `token_hash`, never plaintext — assertion
that no `token_plaintext` / `token` (without `_hash`) column exists.
"""

import re
from pathlib import Path

INIT = Path(__file__).resolve().parent.parent / "postgres" / "init.sql"


def _sql() -> str:
    return INIT.read_text()


def _table_block(name: str) -> str:
    sql = _sql()
    m = re.search(
        rf"CREATE\s+TABLE(\s+IF\s+NOT\s+EXISTS)?\s+{name}\s*\((.*?)\)\s*;",
        sql,
        re.DOTALL | re.IGNORECASE,
    )
    assert m, f"CREATE TABLE for {name} not found"
    return m.group(2)


def test_cc_agent_tokens_has_machine_binding():
    body = _table_block("cc_agent_tokens")
    assert re.search(
        r"\bmachine_id\b\s+TEXT[^,]*NOT\s+NULL",
        body,
        re.IGNORECASE,
    ), "cc_agent_tokens must have NOT NULL `machine_id` TEXT column"
    assert re.search(r"\bmachine_name\b\s+TEXT\b", body, re.IGNORECASE), (
        "cc_agent_tokens must have a `machine_name` TEXT column"
    )


def test_cc_agent_tokens_stores_hash_not_plaintext_anti():
    """Anti: token_hash column is the only token-bearing column; no
    plaintext column may exist."""
    body = _table_block("cc_agent_tokens")
    assert re.search(r"\btoken_hash\b\s+TEXT", body, re.IGNORECASE), (
        "cc_agent_tokens must have `token_hash` TEXT column"
    )
    # Forbid plaintext-leaking column names.
    for forbidden in ("token_plaintext", "token_value", "bearer"):
        assert not re.search(rf"\b{forbidden}\b", body, re.IGNORECASE), (
            f"cc_agent_tokens MUST NOT have a `{forbidden}` column"
        )
    # `token` (bare) is reserved for plaintext too; only `token_hash` allowed.
    assert not re.search(r"\btoken\b\s+TEXT", body, re.IGNORECASE), (
        "cc_agent_tokens MUST store hashes (`token_hash`), not bare `token`"
    )


def test_cc_agent_claim_codes_table_present():
    body = _table_block("cc_agent_claim_codes")
    # FK to users
    assert re.search(
        r"\buser_id\b\s+BIGINT[^,]*REFERENCES\s+users\b",
        body,
        re.IGNORECASE,
    ), "cc_agent_claim_codes.user_id must FK to users"
    # hashed code only — never plaintext
    assert re.search(r"\bcode_hash\b\s+TEXT[^,]*NOT\s+NULL", body, re.IGNORECASE), (
        "cc_agent_claim_codes must have NOT NULL `code_hash` TEXT column"
    )
    assert re.search(
        r"UNIQUE\b.*\bcode_hash\b|\bcode_hash\b[^,]*UNIQUE\b",
        body,
        re.IGNORECASE,
    ), "code_hash must be UNIQUE"
    # expiry
    assert re.search(
        r"\bexpires_at\b\s+TIMESTAMPTZ[^,]*NOT\s+NULL",
        body,
        re.IGNORECASE,
    ), "cc_agent_claim_codes must have NOT NULL `expires_at` TIMESTAMPTZ"
    # single-use marker — nullable, set on claim
    assert re.search(r"\bclaimed_at\b\s+TIMESTAMPTZ\b", body, re.IGNORECASE), (
        "cc_agent_claim_codes must have nullable `claimed_at` TIMESTAMPTZ"
    )
    # machine binding captured on claim
    assert re.search(r"\bmachine_id\b\s+TEXT\b", body, re.IGNORECASE), (
        "cc_agent_claim_codes must have a `machine_id` TEXT column"
    )
    assert re.search(r"\bmachine_name\b\s+TEXT\b", body, re.IGNORECASE), (
        "cc_agent_claim_codes must have a `machine_name` TEXT column"
    )


def test_cc_agent_claim_codes_no_plaintext_anti():
    body = _table_block("cc_agent_claim_codes")
    for forbidden in ("code_plaintext", "code_value", "otc_value"):
        assert not re.search(rf"\b{forbidden}\b", body, re.IGNORECASE), (
            f"cc_agent_claim_codes MUST NOT have a `{forbidden}` column"
        )
    # `code` (bare) reserved for plaintext.
    assert not re.search(r"\bcode\b\s+TEXT", body, re.IGNORECASE), (
        "cc_agent_claim_codes MUST store hashes (`code_hash`), not bare `code`"
    )


def test_agent_release_config_singleton_present():
    body = _table_block("agent_release_config")
    # Singleton: id INT PRIMARY KEY DEFAULT 1 CHECK (id = 1)
    assert re.search(
        r"\bid\b\s+INT[^,]*PRIMARY\s+KEY[^,]*DEFAULT\s+1",
        body,
        re.IGNORECASE,
    ), "agent_release_config must be singleton id INT PRIMARY KEY DEFAULT 1"
    assert re.search(r"CHECK\s*\(\s*id\s*=\s*1\s*\)", body, re.IGNORECASE), (
        "agent_release_config must CHECK (id = 1) — singleton row"
    )
    assert re.search(
        r"\bchannel\b\s+TEXT[^,]*NOT\s+NULL[^,]*DEFAULT\s+'stable'",
        body,
        re.IGNORECASE,
    ), "agent_release_config must have channel TEXT NOT NULL DEFAULT 'stable'"
    assert re.search(r"\bcurrent_version\b\s+TEXT\b", body, re.IGNORECASE), (
        "agent_release_config must have `current_version` TEXT column"
    )
    assert re.search(r"\bmin_compatible_version\b\s+TEXT\b", body, re.IGNORECASE), (
        "agent_release_config must have `min_compatible_version` TEXT column"
    )
    assert re.search(r"\brelease_url_template\b\s+TEXT\b", body, re.IGNORECASE), (
        "agent_release_config must have `release_url_template` TEXT column"
    )
    assert re.search(
        r"\bupdated_at\b\s+TIMESTAMPTZ[^,]*DEFAULT\s+now\(\)",
        body,
        re.IGNORECASE,
    ), "agent_release_config.updated_at must default to now()"
