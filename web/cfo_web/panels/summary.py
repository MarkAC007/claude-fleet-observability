"""/api/summary panel.

KPI quartet: sessions / tokens / tools / errors. The first two come from
Prometheus counters; the last two from ClickHouse event-table COUNT(*).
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
        return {"sessions": 0, "tokens": 0, "tools": 0, "errors": 0, "scope": "denied"}

    # Prometheus side: sessions + tokens.
    sess_promql, s, e, step = prom_build(spec, metric="session_count")
    tok_promql, _, _, _ = prom_build(spec, metric="token_usage")
    sessions = int(_scalar(prom.query_range(sess_promql, start=s, end=e, step=step)))
    tokens = int(_scalar(prom.query_range(tok_promql, start=s, end=e, step=step)))

    # ClickHouse side: tools (tool_result count) + errors (api_error count).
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
    tool_rows = ch.execute(tool_sql, tool_params)
    err_rows = ch.execute(err_sql, err_params)
    tools = int(tool_rows[0]["n"]) if tool_rows else 0
    errors = int(err_rows[0]["n"]) if err_rows else 0

    return {
        "sessions": sessions,
        "tokens": tokens,
        "tools": tools,
        "errors": errors,
    }
