"""PromQL builder for the M3 panel read-path.

Maps a FilterSpec → (promql, range_start, range_end, range_step).

Hard contracts:
  - Scope label selector (`user_account_uuid="..."` or `enduser_id="..."`) is
    ALWAYS the first label for non-admins.
  - `spec.deny_all` → emits a guaranteed-empty PromQL (`vector(0) * 0`)
    so the panel returns no data without an error.
  - Metric names are the prefixed `claude_code_*` form (DESIGN §4). The
    `METRIC_NAMES` registry is the single source of truth used by both
    builder + panel modules.

The OTel-collector Prometheus exporter normalizes dots to underscores and
appends `_total` to counters. The names below match that convention.
"""

from __future__ import annotations

from datetime import datetime

from cfo_web.filters import FilterSpec

METRIC_NAMES: dict[str, str] = {
    "session_count": "claude_code_session_count_total",
    # Anthropic ships the cost gauge with the unit suffix `_USD_total`, not
    # plain `_total` — observed live (GH #35).
    "cost_usage": "claude_code_cost_usage_USD_total",
    # Same shape for tokens: the suffix is `_tokens_total`, not `_total`
    # (GH #27).
    "token_usage": "claude_code_token_usage_tokens_total",
    "lines_of_code": "claude_code_lines_of_code_count_total",
    "pull_request_count": "claude_code_pull_request_count_total",
    "commit_count": "claude_code_commit_count_total",
    # `_seconds_total` is the documented unit suffix for the active-time
    # counter; the previous value had a duplicated `_total_total`.
    "active_time": "claude_code_active_time_seconds_total",
    "code_edit_decision": "claude_code_code_edit_tool_decision_total",
}


def _quote(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def build(
    spec: FilterSpec, *, metric: str
) -> tuple[str, datetime | None, datetime | None, int | None]:
    promql_name = METRIC_NAMES[metric]

    if spec.deny_all:
        return f"({promql_name}) * 0", spec.range_start, spec.range_end, spec.range_step

    # Scope label first. Both account_uuids and enduser_ids can be populated
    # at once when the team filter resolves to a mix of identity types — see
    # the equivalent comment in ch_query.build(). PromQL can't OR two
    # label-matchers inside a single selector, so compose with `or`
    # between two metric expressions.
    account_labels = _scope_account_labels(spec)
    enduser_labels = _scope_enduser_labels(spec)
    aux_labels: list[str] = []
    if spec.team is not None:
        aux_labels.append(f'team="{_quote(spec.team)}"')
    if spec.app_entrypoint is not None:
        aux_labels.append(f'app_entrypoint="{_quote(spec.app_entrypoint)}"')
    if spec.host_name is not None:
        aux_labels.append(f'host_name="{_quote(spec.host_name)}"')

    if account_labels and enduser_labels:
        # `(metric{acct=A} or metric{enduser=B})` — `or` is set-union over
        # series. Aux labels apply to both halves.
        left = _with_selector(promql_name, account_labels + aux_labels)
        right = _with_selector(promql_name, enduser_labels + aux_labels)
        promql = f"({left} or {right})"
    elif account_labels:
        promql = _with_selector(promql_name, account_labels + aux_labels)
    elif enduser_labels:
        promql = _with_selector(promql_name, enduser_labels + aux_labels)
    elif aux_labels:
        promql = _with_selector(promql_name, aux_labels)
    else:
        promql = promql_name

    return promql, spec.range_start, spec.range_end, spec.range_step


def _scope_account_labels(spec: FilterSpec) -> list[str]:
    if not spec.account_uuids:
        return []
    if len(spec.account_uuids) == 1:
        return [f'user_account_uuid="{_quote(spec.account_uuids[0])}"']
    joined = "|".join(_quote(u) for u in spec.account_uuids)
    return [f'user_account_uuid=~"{joined}"']


def _scope_enduser_labels(spec: FilterSpec) -> list[str]:
    if not spec.enduser_ids:
        return []
    if len(spec.enduser_ids) == 1:
        return [f'enduser_id="{_quote(spec.enduser_ids[0])}"']
    joined = "|".join(_quote(u) for u in spec.enduser_ids)
    return [f'enduser_id=~"{joined}"']


def _with_selector(promql_name: str, labels: list[str]) -> str:
    if not labels:
        return promql_name
    return f"{promql_name}{{{', '.join(labels)}}}"
