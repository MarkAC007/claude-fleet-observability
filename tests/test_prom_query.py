"""PromQL builder + Prometheus client.

Contracts:
  - The scope label selector (account_uuid="..." OR enduser_id="...") is the
    first label inside the metric selector for non-admins.
  - Range / step is derived from FilterSpec.range_{start,end,step}.
  - `spec.deny_all` → builder emits an `absent(...) == 1` formulation so
    the query returns zero/empty without an error.
  - The Anthropic-published metrics (DESIGN §4 table) are supported via the
    `METRIC_NAMES` registry — using the prefixed `claude_code.<name>` form.
"""

from __future__ import annotations

from datetime import datetime, timezone

from cfo_web.filters import FilterSpec
from cfo_web.prom_query import METRIC_NAMES, build


def _spec(**kw) -> FilterSpec:
    s = FilterSpec(
        range_start=datetime(2026, 5, 1, tzinfo=timezone.utc),
        range_end=datetime(2026, 6, 1, tzinfo=timezone.utc),
        range_step=21600,
    )
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def test_known_metric_names_table():
    # The seven metrics named in DESIGN §4. Names corrected against the
    # live metric series in 2026-06 (GH #27, #35): cost has `_USD_total`,
    # tokens has `_tokens_total`, active_time has `_seconds_total`.
    assert METRIC_NAMES["session_count"] == "claude_code_session_count_total"
    assert METRIC_NAMES["cost_usage"] == "claude_code_cost_usage_USD_total"
    assert METRIC_NAMES["token_usage"] == "claude_code_token_usage_tokens_total"
    assert METRIC_NAMES["lines_of_code"] == "claude_code_lines_of_code_count_total"
    assert METRIC_NAMES["pull_request_count"] == "claude_code_pull_request_count_total"
    assert METRIC_NAMES["commit_count"] == "claude_code_commit_count_total"
    assert METRIC_NAMES["active_time"] == "claude_code_active_time_seconds_total"


def test_empty_spec_admin_no_label_selector():
    promql, start, end, step = build(_spec(), metric="session_count")
    # Admin + no filters → bare metric (no labels)
    assert promql.startswith("claude_code_session_count_total")
    assert "{" not in promql.split("[")[0] or promql.split("[")[0].endswith(
        "claude_code_session_count_total"
    )
    assert start == datetime(2026, 5, 1, tzinfo=timezone.utc)
    assert end == datetime(2026, 6, 1, tzinfo=timezone.utc)
    assert step == 21600


def test_account_uuid_scope_first_selector():
    spec = _spec(account_uuids=["acc_M"])
    promql, _, _, _ = build(spec, metric="token_usage")
    # First label inside the selector braces is the scope key.
    lbrace = promql.index("{")
    rbrace = promql.index("}")
    label_text = promql[lbrace + 1 : rbrace]
    first_label = label_text.split(",")[0].strip()
    assert first_label.startswith(
        'user_account_uuid="acc_M"'
    ) or first_label.startswith('account_uuid="acc_M"')


def test_enduser_id_scope_first_selector():
    spec = _spec(enduser_ids=["e@a"])
    promql, _, _, _ = build(spec, metric="cost_usage")
    lbrace = promql.index("{")
    rbrace = promql.index("}")
    label_text = promql[lbrace + 1 : rbrace]
    first_label = label_text.split(",")[0].strip()
    assert first_label.startswith('enduser_id="e@a"')


def test_app_entrypoint_label_appears():
    spec = _spec(account_uuids=["acc_M"], app_entrypoint="cli")
    promql, _, _, _ = build(spec, metric="session_count")
    assert 'app_entrypoint="cli"' in promql


def test_team_label_for_claude_code():
    spec = _spec(account_uuids=["acc_M"], team="platform", source="claude_code")
    promql, _, _, _ = build(spec, metric="session_count")
    assert 'team="platform"' in promql


def test_deny_all_emits_safe_zero_query():
    spec = _spec(deny_all=True)
    promql, _, _, _ = build(spec, metric="session_count")
    # Anything that resolves to no series under the metric — `* 0` is safe
    # against missing or present metrics alike.
    assert "vector(0)" in promql or "* 0" in promql or "absent(" in promql


def test_unknown_metric_raises():
    import pytest

    spec = _spec()
    with pytest.raises(KeyError):
        build(spec, metric="not_a_real_metric")
