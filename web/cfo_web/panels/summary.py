"""/api/summary panel.

KPI quartet: sessions / tokens / tools / errors. Sessions and tools/errors
come from ClickHouse event counts; tokens + cost come from Prometheus.
Sessions used to use the `claude_code_session_count_total` Prom metric,
which Anthropic's collector does not emit in practice — so the UI showed
0 even with real activity. Counting `DISTINCT session_id` in ClickHouse
matches what the Sessions table panel sees (#28).
"""

from __future__ import annotations

from cfo_web.ch_client import ChClient
from cfo_web.ch_query import build as ch_build
from cfo_web.filters import parse_query
from cfo_web.prom_client import PromClient
from cfo_web.prom_query import build as prom_build
from cfo_web.scope import AuthCtx, scope_to_filter
from cfo_web.users import UserStore


def _scalar(rows: list[dict]) -> float:
    """Reduce a Prometheus query_range result to a single scalar (sum across
    series, last bucket per series)."""
    total = 0.0
    for series in rows:
        values = series.get("values") or []
        if not values:
            continue
        try:
            total += float(values[-1][1])
        except (TypeError, ValueError, IndexError):
            continue
    return total


def summary(
    ctx: AuthCtx,
    params: dict,
    *,
    ch: ChClient,
    prom: PromClient,
    store: UserStore,
) -> dict:
    spec = parse_query(params, store=store)
    spec = scope_to_filter(spec, ctx)

    if spec.deny_all:
        return {
            "sessions": 0, "tokens": 0, "tools": 0, "errors": 0, "cost_usd": 0.0,
            "scope": "denied",
        }

    # Prometheus side: tokens + cost (both are real, scraped counters).
    tok_promql, s, e, step = prom_build(spec, metric="token_usage")
    cost_promql, _, _, _ = prom_build(spec, metric="cost_usage")
    tokens = int(_scalar(prom.query_range(tok_promql, start=s, end=e, step=step)))
    cost_usd = round(_scalar(prom.query_range(cost_promql, start=s, end=e, step=step)), 4)

    # ClickHouse side: sessions (DISTINCT session_id), tools (tool_result
    # count), errors (api_error count).
    sess_sql, sess_params = ch_build(
        spec,
        "SELECT COUNT(DISTINCT session_id) AS n FROM cfo.claude_events",
        event_names=["user_prompt", "tool_result", "api_request", "api_error"],
    )
    tool_sql, tool_params = ch_build(
        spec,
        "SELECT COUNT(*) AS n FROM cfo.claude_events",
        event_names=["tool_result"],
    )
    err_sql, err_params = ch_build(
        spec,
        "SELECT COUNT(*) AS n FROM cfo.claude_events",
        event_names=["api_error"],
    )
    sess_rows = ch.execute(sess_sql, sess_params)
    tool_rows = ch.execute(tool_sql, tool_params)
    err_rows = ch.execute(err_sql, err_params)
    sessions = int(sess_rows[0]["n"]) if sess_rows else 0
    tools = int(tool_rows[0]["n"]) if tool_rows else 0
    errors = int(err_rows[0]["n"]) if err_rows else 0

    return {
        "sessions": sessions,
        "tokens": tokens,
        "tools": tools,
        "errors": errors,
        "cost_usd": cost_usd,
    }
