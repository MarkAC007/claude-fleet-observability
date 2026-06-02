"""M5 Postgres schema invariants — skills_registry lifecycle columns +
new skill_optins table.

DESIGN §4 lists the M1 table shape; §7's state machine (`draft→review→
approved→rejected→deprecated`) needs audit columns we deferred. This test
asserts each column lands with the correct type / nullability + the new
opt-in table is keyed by skill *name* (so opting in survives version bumps).

Anti: `skills_registry` MUST NOT gain a `content_blob` / `content_bytes` /
`payload` column in M5 — uploaded-content storage is M6 work. The bundled
path serves content from `skill-bundle/` on disk.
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


def test_skills_registry_has_requirement_column():
    body = _table_block("skills_registry")
    assert re.search(r"\brequirement\b\s+TEXT[^,]*NOT\s+NULL", body, re.IGNORECASE), (
        "skills_registry must have a NOT NULL `requirement` column"
    )
    assert re.search(
        r"CHECK\s*\(\s*requirement\s+IN\s*\(\s*'mandatory'\s*,\s*'recommended'\s*\)\s*\)",
        body,
        re.IGNORECASE,
    ), "requirement must be CHECK-constrained to ('mandatory','recommended')"


def test_skills_registry_has_lifecycle_audit_columns():
    body = _table_block("skills_registry")
    required = [
        ("submitted_at", "TIMESTAMPTZ"),
        ("rejected_at", "TIMESTAMPTZ"),
        ("rejected_by_user_id", "BIGINT"),
        ("rejection_reason", "TEXT"),
        ("deprecated_at", "TIMESTAMPTZ"),
        ("deprecated_by_user_id", "BIGINT"),
    ]
    for col, typ in required:
        assert re.search(rf"\b{col}\b\s+{typ}\b", body, re.IGNORECASE), (
            f"skills_registry must have `{col} {typ}`"
        )


def test_skill_optins_table_present_keyed_by_name():
    body = _table_block("skill_optins")
    # user_id FK to users
    assert re.search(
        r"\buser_id\b\s+BIGINT[^,]*REFERENCES\s+users\b",
        body,
        re.IGNORECASE,
    ), "skill_optins.user_id must FK to users"
    # name not id — opt-in survives version bumps
    assert re.search(r"\bskill_name\b\s+TEXT\b", body, re.IGNORECASE), (
        "skill_optins must key by skill_name (TEXT), not skill_id"
    )
    # opted_in_at timestamp default now()
    assert re.search(
        r"\bopted_in_at\b\s+TIMESTAMPTZ[^,]*DEFAULT\s+now\(\)",
        body,
        re.IGNORECASE,
    ), "skill_optins.opted_in_at must default to now()"
    # uniqueness — one opt-in per (user, name)
    assert re.search(
        r"UNIQUE\s*\(\s*user_id\s*,\s*skill_name\s*\)",
        body,
        re.IGNORECASE,
    ), "skill_optins must have UNIQUE(user_id, skill_name)"


def test_skills_registry_no_content_blob_anti():
    """Anti: uploaded-content storage is M6 work. The schema must not gain a
    blob column in M5; bundled content stays on disk under skill-bundle/."""
    body = _table_block("skills_registry")
    for forbidden in ("content_blob", "content_bytes", "payload"):
        assert not re.search(rf"\b{forbidden}\b", body, re.IGNORECASE), (
            f"skills_registry must NOT have a {forbidden} column in M5"
        )
