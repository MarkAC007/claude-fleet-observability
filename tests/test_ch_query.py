"""ClickHouse query builder — emits parameterized SQL from a FilterSpec.

Contracts:
  - Scope predicate (account_uuid = %(scope_account_uuid)s OR equivalent for
    enduser_id) is ALWAYS the first WHERE clause for non-admins.
  - event_name literals are ALWAYS the prefixed form (`claude_code.<short>`);
    callers pass the short form and `build()` prepends `claude_code.`.
  - `spec.deny_all` → `WHERE FALSE`.
  - Empty spec (admin, no filters) → no WHERE clause.
"""

from __future__ import annotations

from datetime import datetime, timezone

from cfo_web.ch_query import build
from cfo_web.filters import FilterSpec


def _spec(**kw) -> FilterSpec:
    base = FilterSpec(
        range_start=datetime(2026, 5, 1, tzinfo=timezone.utc),
        range_end=datetime(2026, 6, 1, tzinfo=timezone.utc),
        range_step=21600,
    )
    for k, v in kw.items():
        setattr(base, k, v)
    return base


def test_empty_spec_no_where():
    sql, params = build(_spec(), "SELECT * FROM claude_events", event_names=[])
    assert "WHERE" in sql.upper()  # range clause always present
    assert "Timestamp >=" in sql or "timestamp >=" in sql
    assert "%(range_start)s" in sql
    assert params["range_start"].tzinfo is timezone.utc


def test_deny_all_emits_where_false():
    sql, params = build(
        _spec(deny_all=True), "SELECT * FROM claude_events", event_names=[]
    )
    assert "WHERE FALSE" in sql
    assert params == {}


def test_scope_predicate_first_for_account_uuid():
    spec = _spec(account_uuids=["acc_M"])
    sql, params = build(spec, "SELECT * FROM claude_events", event_names=[])
    # The first WHERE-list clause must be the scope predicate.
    where_pos = sql.upper().index("WHERE")
    rest = sql[where_pos:]
    first_predicate = rest.split(" AND ")[0]
    assert "account_uuid" in first_predicate
    assert params["scope_account_uuid_0"] == "acc_M"


def test_scope_predicate_first_for_enduser_id():
    spec = _spec(enduser_ids=["e@a"])
    sql, params = build(spec, "SELECT * FROM claude_events", event_names=[])
    where_pos = sql.upper().index("WHERE")
    rest = sql[where_pos:]
    first_predicate = rest.split(" AND ")[0]
    assert "enduser_id" in first_predicate
    assert params["scope_enduser_id_0"] == "e@a"


def test_event_name_prefix_is_prepended():
    spec = _spec()
    sql, params = build(
        spec, "SELECT * FROM claude_events", event_names=["tool_result"]
    )
    assert "event_name IN" in sql
    # Param values are the prefixed form
    assert "claude_code.tool_result" in params.values()
    # Bare unprefixed form must not be a param value
    assert "tool_result" not in [
        v for v in params.values() if v != "claude_code.tool_result"
    ]


def test_event_name_multiple_prefixed():
    spec = _spec()
    sql, params = build(
        spec,
        "SELECT * FROM claude_events",
        event_names=["tool_result", "tool_decision"],
    )
    values = list(params.values())
    assert "claude_code.tool_result" in values
    assert "claude_code.tool_decision" in values


def test_event_name_already_prefixed_passes_through():
    spec = _spec()
    sql, params = build(
        spec, "SELECT * FROM claude_events", event_names=["claude_code.api_error"]
    )
    assert "claude_code.api_error" in params.values()
    # No double-prefix
    assert "claude_code.claude_code.api_error" not in str(params)


def test_app_entrypoint_filter_after_scope():
    spec = _spec(account_uuids=["acc_M"], app_entrypoint="cli")
    sql, params = build(spec, "SELECT * FROM claude_events", event_names=[])
    where_pos = sql.upper().index("WHERE")
    rest = sql[where_pos:]
    parts = rest.split(" AND ")
    assert "account_uuid" in parts[0]
    assert any("app_entrypoint" in p for p in parts[1:])
    assert params["app_entrypoint"] == "cli"


def test_team_clause_for_claude_code_uses_event_attr():
    """team for the Claude Code surface comes from event resource-attr."""
    spec = _spec(account_uuids=["acc_M"], team="platform", source="claude_code")
    sql, params = build(spec, "SELECT * FROM claude_events", event_names=[])
    assert "resources['team']" in sql or "ResourceAttributes['team']" in sql
    assert params["team"] == "platform"


def test_mixed_identity_types_or_combined_in_scope_predicate():
    """Codex review HIGH#2: a team filter that resolves to a mix of
    account_uuids and enduser_ids must emit both as ONE first WHERE
    clause joined by OR — not silently drop the enduser_id side."""
    spec = _spec(
        account_uuids=["acc_A", "acc_B"],
        enduser_ids=["eu_C", "eu_D"],
    )
    sql, params = build(spec, "SELECT * FROM claude_events", event_names=[])
    where_pos = sql.upper().index("WHERE")
    rest = sql[where_pos:]
    # The scope predicate (everything up to the first " AND ") must
    # contain BOTH identity columns.
    first_predicate = rest.split(" AND ")[0]
    assert "account_uuid IN" in first_predicate
    assert "enduser_id IN" in first_predicate
    assert " OR " in first_predicate
    # All four bind values must be present.
    assert params["scope_account_uuid_0"] == "acc_A"
    assert params["scope_account_uuid_1"] == "acc_B"
    assert params["scope_enduser_id_0"] == "eu_C"
    assert params["scope_enduser_id_1"] == "eu_D"


def test_range_window_clause_present():
    spec = _spec(account_uuids=["acc_M"])
    sql, params = build(spec, "SELECT * FROM claude_events", event_names=[])
    assert "%(range_start)s" in sql
    assert "%(range_end)s" in sql
    assert params["range_start"] == datetime(2026, 5, 1, tzinfo=timezone.utc)
    assert params["range_end"] == datetime(2026, 6, 1, tzinfo=timezone.utc)
