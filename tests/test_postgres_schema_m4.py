"""M4 Postgres invariants — telemetry_settings (single row) + redaction_rules tables.

Asserts the two new tables exist with the expected shape, and that
`telemetry_settings` carries the CHECK (id = 1) single-row constraint
borrowed from the `brand` table.

Anti: no `raw_api_bodies` / `OTEL_LOG_RAW_API_BODIES` / `log_raw_bodies`
column on `telemetry_settings` — that flag is compile-time gated per
DESIGN §9 and must never become a runtime toggle.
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


def test_telemetry_settings_single_row():
    body = _table_block("telemetry_settings")
    # Borrows brand's CHECK (id = 1) single-row pattern.
    assert re.search(r"\bid\s+INT[^,]*PRIMARY\s+KEY[^,]*DEFAULT\s+1", body, re.IGNORECASE), (
        "telemetry_settings.id must be INT PRIMARY KEY DEFAULT 1 (single-row)"
    )
    assert re.search(r"CHECK\s*\(\s*id\s*=\s*1\s*\)", body, re.IGNORECASE), (
        "telemetry_settings must have CHECK (id = 1) — single-row table"
    )


def test_telemetry_settings_carries_otel_log_flags():
    body = _table_block("telemetry_settings")
    # The three flags admins can flip — DESIGN §9 Claude Code surface table.
    for col in ("log_user_prompts", "log_tool_details", "log_tool_content"):
        assert re.search(rf"\b{col}\b\s+BOOLEAN", body, re.IGNORECASE), (
            f"telemetry_settings.{col} BOOLEAN missing"
        )


def test_telemetry_settings_carries_otlp_fields():
    body = _table_block("telemetry_settings")
    for col in ("otlp_endpoint", "otlp_protocol", "otlp_headers"):
        assert re.search(rf"\b{col}\b\s+TEXT", body, re.IGNORECASE), (
            f"telemetry_settings.{col} TEXT missing"
        )


def test_telemetry_settings_has_updated_at():
    body = _table_block("telemetry_settings")
    assert re.search(r"\bupdated_at\b\s+TIMESTAMPTZ", body, re.IGNORECASE), (
        "telemetry_settings.updated_at TIMESTAMPTZ missing"
    )


def test_no_raw_api_bodies_runtime_toggle():
    """Anti — DESIGN §9: raw API bodies is compile-time only, never a runtime toggle."""
    body = _table_block("telemetry_settings")
    # None of these forbidden substrings may appear as a column.
    forbidden_substrs = ("raw_api_bodies", "raw_bodies", "log_raw")
    lower = body.lower()
    bad = [s for s in forbidden_substrs if s in lower]
    assert not bad, (
        f"telemetry_settings must not expose a raw-bodies runtime toggle; "
        f"forbidden substrings present: {bad}"
    )


def test_redaction_rules_table_present_with_enum_checks():
    body = _table_block("redaction_rules")
    # Enumerated surface + action — keeps user input out of YAML.
    surface_check = re.search(
        r"\bsurface\b[^,]*CHECK\s*\([^)]*IN\s*\(([^)]*)\)\)",
        body,
        re.IGNORECASE,
    )
    assert surface_check, "redaction_rules.surface must have CHECK IN (...) enum"
    surfaces = surface_check.group(1).lower()
    for s in ("'cowork'", "'claude_code'", "'both'"):
        assert s in surfaces, f"redaction_rules.surface enum missing {s}"

    action_check = re.search(
        r"\baction\b[^,]*CHECK\s*\([^)]*IN\s*\(([^)]*)\)\)",
        body,
        re.IGNORECASE,
    )
    assert action_check, "redaction_rules.action must have CHECK IN (...) enum"
    actions = action_check.group(1).lower()
    for a in ("'drop'", "'hash'", "'redact'", "'sample'"):
        assert a in actions, f"redaction_rules.action enum missing {a}"


def test_redaction_rules_columns_and_audit_link():
    body = _table_block("redaction_rules")
    # Target attribute + optional pattern + active flag + audit linkage.
    assert re.search(r"\btarget_attr\b\s+TEXT", body, re.IGNORECASE)
    assert re.search(r"\bpattern\b\s+TEXT", body, re.IGNORECASE)
    assert re.search(r"\bactive\b\s+BOOLEAN", body, re.IGNORECASE)
    assert re.search(
        r"created_by_user_id\s+BIGINT[^,]*REFERENCES\s+users\s*\(\s*id\s*\)",
        body,
        re.IGNORECASE,
    ), "redaction_rules.created_by_user_id must FK to users(id)"
    assert re.search(r"\bcreated_at\b\s+TIMESTAMPTZ", body, re.IGNORECASE)
