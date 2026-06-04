"""Synthetic event seeder — §16 mitigation.

The seeder generates rows for two surfaces:
  1. Claude Code surface — user with account_uuid set, team via event
     resource-attr.
  2. Cowork surface — user with enduser_id set, team via Postgres `users.team`
     join (event has NO `team` resource attr).

Unit test: drive `generate_events()` and `generate_metrics()` (pure) and
assert shape, two-paths team attribution, and counts.
"""

from __future__ import annotations

from scripts.seed_synthetic_events import (
    COWORK_USER,
    CC_USER,
    generate_events,
    generate_metrics,
)


def test_generate_events_produces_both_surfaces():
    events = generate_events(seed=42, count=100)
    cc = [e for e in events if e["account_uuid"] == CC_USER["account_uuid"]]
    cw = [e for e in events if e["enduser_id"] == COWORK_USER["enduser_id"]]
    assert cc, "Claude Code surface events missing"
    assert cw, "Cowork surface events missing"


def test_cc_surface_has_team_resource_attr():
    """Claude Code: team is on event resource-attrs."""
    events = generate_events(seed=42, count=20)
    cc = [e for e in events if e["account_uuid"] == CC_USER["account_uuid"]]
    assert cc
    sample = cc[0]
    assert "resources" in sample
    assert sample["resources"].get("team") == CC_USER["team"]


def test_cowork_surface_has_no_team_resource_attr():
    """Cowork: team is NOT on event resource-attrs; it's resolved via Postgres."""
    events = generate_events(seed=42, count=20)
    cw = [e for e in events if e["enduser_id"] == COWORK_USER["enduser_id"]]
    assert cw
    for e in cw:
        # Either missing OR explicitly empty.
        assert not (e.get("resources") or {}).get("team"), (
            "Cowork events must NOT carry team in resource-attrs"
        )


def test_event_names_use_prefixed_form():
    events = generate_events(seed=42, count=30)
    for e in events:
        assert e["event_name"].startswith("claude_code."), (
            f"non-prefixed event_name: {e['event_name']}"
        )


def test_generate_metrics_covers_anthropic_metrics():
    metrics = generate_metrics(seed=42)
    names = {m["name"] for m in metrics}
    expected = {
        "claude_code_session_count_total",
        "claude_code_token_usage_tokens_total",
        "claude_code_commit_count_total",
        "claude_code_pull_request_count_total",
        "claude_code_lines_of_code_count_total",
    }
    missing = expected - names
    assert not missing, f"missing metrics: {missing}"


def test_metrics_carry_join_key_labels():
    metrics = generate_metrics(seed=42)
    cc = [
        m
        for m in metrics
        if m["labels"].get("user_account_uuid") == CC_USER["account_uuid"]
    ]
    cw = [
        m for m in metrics if m["labels"].get("enduser_id") == COWORK_USER["enduser_id"]
    ]
    assert cc, "missing Claude Code metric series"
    assert cw, "missing Cowork metric series"
